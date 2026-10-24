"""Title-guided, source-preserving Korean whole-video summaries.

Qwen chooses original factual sentences and the overall topic. Python binds
owners, preserves factual wording and assembles one paragraph. This prevents
unsupported causal claims from entering the factual body.
"""
from dataclasses import asdict
import hashlib
import json
import logging
import re
import time

from .analysis_generation import encoded
from .analysis_schema import snapshot_hash, validate_source
from .analysis_validation import fail
from .errors import DomainError
from .summary_context import prepare_chapters, chapter_digest
from .summary_source import POLICY, CRITICAL, analyzer, source_frames, rank, assemble

PIPELINE = 'qwen35-title-guided-source-summary-v4'
SAMPLING = dict(temperature=.2, top_p=.8, presence_penalty=.2)
MAX_CALLS = 256


def fingerprint(model):
    return hashlib.sha256(encoded([PIPELINE, model.fingerprint, SAMPLING, asdict(POLICY)]).encode()).hexdigest()


def units(source, model, check):
    """Compatibility tokenizer helper: visit every nonblank original character."""
    result=[];cap=max(32,model.spec.source_token_budget//3)
    for row in source.segments:
        remaining=row.text
        while remaining.strip():
            check();lo,hi=1,len(remaining)
            while lo<hi:
                mid=(lo+hi+1)//2
                if model.token_count(remaining[:mid])<=cap:lo=mid
                else:hi=mid-1
            text,remaining=remaining[:lo],remaining[lo:]
            result.append(dict(id=f'u{len(result)+1:05}',text=text,source_ids=[row.id],critical=bool(CRITICAL.search(text))))
            if len(result)>20000:fail('SUMMARY_LIMIT','전체 요약의 처리 단위 한도를 초과했습니다.')
    return result


def sentence_count(text):
    return len(re.findall(r'[.!?。！？](?!\d)(?=\s|$)',text))


def topic_terms(banks):
    """Ground the introductory subject too: Qwen selects, never invents labels."""
    ignored={'것','수','때','등','가지','번째','내용','부분','경우','사람','주변','가능'}
    def nouns(text):
        return [t.form for t in analyzer().tokenize(text)
                if t.tag in ('NNG','NNP','SL') and t.form not in ignored]
    terms=[]
    framing={'자료','표','결과','관리','검수','준비','정리','확인','공유','기초','기본','원칙','방법','실천'}
    for bank in banks:
        corpus=set(n for r in bank['records'] for n in nouns(r['text']))
        tokens=[t for t in analyzer().tokenize(bank['title'])
                if t.tag in ('NNG','NNP','SL') and t.form not in ignored]
        if (bank['trusted'] and tokens and not re.search(r'[?？]',bank['title'])
                and all(t.form in corpus|framing for t in tokens)):
            title=bank['title'][tokens[0].start:tokens[-1].start+tokens[-1].len]
        else:
            title=' '.join(t.form for t in tokens if t.form in corpus)
        if not title:
            title=' '.join(nouns(bank['records'][0]['text'])[:3])
        if title and len(title)<=60:terms.append(title)
    terms=list(dict.fromkeys(terms))
    if not terms:fail('SUMMARY_TOPIC_INVALID','원문에서 영상의 중심 주제를 확인하지 못했습니다.')
    return terms


def join_topics(terms):
    return ', '.join(t for t in terms if not any(t!=other and t in other for other in terms))


def generate(source, model, check, *, checkpoint=None, save=None, phase=None, chapters=None):
    source=validate_source(source,require_text=True);chapters=prepare_chapters(source,chapters)
    binding=chapter_digest(chapters);token=fingerprint(model);digest=snapshot_hash(source)
    state=json.loads(encoded(checkpoint or {}));began=time.perf_counter();calls=0
    if state and (state.get('fingerprint')!=token or state.get('snapshot_hash')!=digest or state.get('chapter_hash')!=binding):
        fail('CHECKPOINT_INCOMPATIBLE','전체 요약의 저장 자막·목차 제목·설정이 변경됐습니다.')
    state.update(fingerprint=token,snapshot_hash=digest,chapter_hash=binding)
    cache=state.setdefault('cache',{})
    if phase:phase('loading')
    model.start(check)
    if phase:phase('chunking')
    frames=source_frames(source,chapters,check)
    banks=[]
    for chapter in chapters:
        check();owned=[r for r in frames if chapter['id'] in r['chapter_ids']]
        if any(r['nominal'] and r['critical'] for r in owned):
            fail('SUMMARY_SENTENCE_INVALID','중요한 조건·금지 사항이 불완전한 자막입니다. 해당 자막을 검수한 뒤 다시 요청해주세요.')
        owned=[r for r in owned if not r['nominal']]
        if not owned:fail('SUMMARY_SENTENCE_INVALID','목차에 완결된 설명이 부족합니다. 명사만 나열된 자막을 검수한 뒤 다시 요청해주세요.')
        candidates=rank(owned,chapter['title'])
        banks.append(dict(id=chapter['id'],title=chapter['title'],records=candidates,
                          trusted=chapter['_source_revision']==source.source_revision))
    titles=[c['title'] for c in chapters]
    subjects=topic_terms(banks)

    def request(prompt,schema,validate,stage):
        nonlocal calls
        check();key=hashlib.sha256(encoded([stage,prompt,schema]).encode()).hexdigest()
        if key in cache:
            try:return validate(cache[key])
            except DomainError:cache.pop(key)
        for attempt in range(2):
            check();calls+=1
            if calls>MAX_CALLS:fail('SUMMARY_LIMIT','전체 요약의 모델 요청 한도를 초과했습니다.')
            started=time.perf_counter()
            try:
                value=getattr(model,'generate_summary',model.generate)(prompt,schema,check)
                result=validate(value);cache[key]=value
                if save:save(state)
                return result
            except DomainError as exc:
                logging.getLogger('uvicorn.error').warning('summary_validation %s',encoded(dict(
                    stage=stage,attempt=attempt+1,code=getattr(exc,'code',None),chapter_count=len(chapters),
                    elapsed_seconds=round(time.perf_counter()-started,3))))
                if attempt:raise
                prompt+='\n검증 오류: '+str(exc)+' 지정된 목차마다 허용된 원문만 선택하고 topics도 후보에서만 고른다.'
        raise AssertionError('unreachable')

    # Keep complete title slots together. Each slot has a bounded source bank;
    # no chapter competes with a longer chapter for its presence in the output.
    groups=[];group=[]
    for bank in banks:
        wire=lambda bs:[dict(id=b['id'],title=b['title'],sentences=[r['text'] for r in b['records']]) for b in bs]
        if model.token_count(encoded([titles,wire(group+[bank])]))>model.spec.source_token_budget:
            if not group:fail('SUMMARY_INPUT_TOO_LONG','목차 핵심 원문의 입력 크기를 맞추지 못했습니다.')
            groups.append(group);group=[]
            if model.token_count(encoded([titles,wire([bank])]))>model.spec.source_token_budget:
                fail('SUMMARY_INPUT_TOO_LONG','목차 핵심 원문의 입력 크기를 맞추지 못했습니다.')
        group.append(bank)
    if group:groups.append(group)
    if phase:phase('summary')
    selected=[];topic=None;limit=3 if len(chapters)<=3 else 2 if len(chapters)<=6 else 1
    for group_index,group in enumerate(groups):
        slots={b['id']+' '+b['title']:b for b in group}
        properties={key:dict(type='array',minItems=1,maxItems=min(limit,len(b['records'])),
                    items=dict(type='string',enum=[r['text'] for r in b['records']])) for key,b in slots.items()}
        props=dict(selected=dict(type='object',properties=properties,required=list(properties),additionalProperties=False))
        if topic is None:props['topics']=dict(type='array',minItems=1,maxItems=3,items=dict(type='string',enum=subjects))
        schema=dict(type='object',properties=props,required=list(props),additionalProperties=False)
        prompt=('영상 전체 요약에 사용할 핵심 원문을 고른다. 각 목차 제목에 답하는 개념의 정의·원칙·실행 방법을 '
                '각 슬롯에서 1~'+str(limit)+'개씩 고른다. 선택은 반드시 원문 문장 그대로다. '
                '제목 소개·인사·개별 사례·단순한 기록 번호는 제외하고 반복은 줄인다. '
                'topics에는 전체 학습의 중심 주제를 후보에서 1~3개 고른다. 겹치는 단어보다 구체적인 주제구를 고른다. '
                '전체 목차: '+encoded(titles)+'\n주제 후보: '+encoded(subjects)+'\n자료:\n'+encoded({key:[r['text'] for r in b['records']] for key,b in slots.items()}))
        def validate(value):
            if not isinstance(value,dict) or set(value)!=set(props) or not isinstance(value.get('selected'),dict) or set(value['selected'])!=set(slots):
                fail('OUTPUT_INVALID','모든 목차의 원문 선택 결과를 반환해주세요.')
            records=[]
            for key,b in slots.items():
                texts=value['selected'][key];allowed={r['text']:r for r in b['records']}
                if not isinstance(texts,list) or not 1<=len(texts)<=min(limit,len(allowed)) or any(not isinstance(t,str) or t not in allowed for t in texts):
                    fail('SUMMARY_SOURCE_MISMATCH','요약에 원문 밖의 문장이나 다른 목차의 내용을 선택했습니다.')
                # Repeating an allowed source is safely normalizable; it must
                # neither duplicate the paragraph nor fail an otherwise valid video.
                records.extend(allowed[t] for t in dict.fromkeys(texts))
            subject=None
            if 'topics' in props:
                terms=value['topics']
                if not isinstance(terms,list) or not 1<=len(terms)<=3 or any(not isinstance(t,str) or t not in subjects for t in terms):
                    fail('SUMMARY_TOPIC_INVALID','영상의 중심 주제를 허용된 후보에서만 선택해주세요.')
                subject=join_topics(list(dict.fromkeys(terms)))
                if len(chapters)>len(set(terms)):subject+=' 등'
            return subject,records
        subject,chosen=request(prompt,schema,validate,'title_selection')
        if topic is None:topic=subject
        selected.extend(chosen)
    # Mandatory safety statements never disappear through model selection.
    selected.extend(b['records'][0] for b in banks)
    selected.extend(r for r in frames if r['critical'])
    selected=list({r['id']:r for r in selected}.values())
    claims=assemble(selected,topic,chapters,source_chars=sum(len(r['text']) for r in frames))
    summary=' '.join(c['text'] for c in claims)
    if not 3<=sentence_count(summary)<=10:fail('SUMMARY_INCOMPLETE','전체 요약은 3~10개의 완결된 문장이어야 합니다.')
    return dict(summary=summary,summary_evidence=claims,diagnostics=dict(
        mode='title_guided_source_preserving',chapter_hash=binding,chapter_count=len(chapters),
        sentence_count=sentence_count(summary),source_units=len(frames),unique_units=len(frames),
        input_chunks=len(groups),compression_levels=0,generation_calls=calls,
        selected_units=len(selected),source_cues=len(source.segments),total_seconds=time.perf_counter()-began))
