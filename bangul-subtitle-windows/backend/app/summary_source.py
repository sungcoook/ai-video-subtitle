"""Title-conditioned source retrieval and conservative sentence assembly.

Only the summary view is transformed. Original cues, ownership and times remain
unchanged. Retrieval scores measure relevance, never factual entailment.
"""
from bisect import bisect_left, bisect_right
from collections import Counter
from dataclasses import dataclass
import math
import re

from .analysis_validation import fail
from .sentence_segmentation import _analyzer


@dataclass(frozen=True)
class SummaryPolicy:
    candidates_per_chapter: int = 8
    title_weight: float = .55
    redundancy_penalty: float = .25
    max_sentence_chars: int = 600
    max_joined_clauses: int = 3


POLICY = SummaryPolicy()
CRITICAL = re.compile(r'금지|중단|중지|안\s*(?:됩|되|돼)|말아야|하지\s*마|지\s*마세요|지\s*말아요|말고|멈추')
META = re.compile(r'안녕하세요|반갑습니다|모시고|보겠습니다|읽어\s*보|기쁘게|교육을\s*진행할|교육은.{0,15}진행|이야기.{0,15}하겠습니다|교수님|퀴즈|오늘.{0,35}(?:교육|배운|공부|감사)|중요한\s*사실이\s*하나|(?:수칙|사항|내용).{0,20}(?:기억|실천)')
DEPENDENT = re.compile(r'^(?:특히\s*)?(?:이때|이것|이\s*내용|이는|다음은|모든\s*사람이|사람들은\s*각각|그렇기에|이렇듯)')
FILLER = re.compile(r'^(?:(?:네|예|음|어|자|맞습니다|그렇습니다)[,.]\s*)+')
ORDINAL = re.compile(r'^(?:첫|두|세|네|다섯|여섯|일곱|여덟|아홉|열|\d+)\s*번째\s*[,.:]\s*')
STOP = set('것 수 때 등 가지 번째 부분 내용 경우 이후 방법 우리 오늘 여러분 지금 다음 네 이 저 그 사람 주변'.split())
IMPERATIVE = re.compile(r'(?:세요|십시오|말아요)[.!。！]?\s*$')
SCOPE = re.compile(r'(?:다음|아래)\s*(?:의\s*)?(?:수칙|사항|방법|단계|절차)')


def analyzer():
    return _analyzer()  # Existing pinned Kiwi; no new weights/dependencies.


def content(text):
    return {t.form for t in analyzer().tokenize(text)
            if (t.tag.startswith(('NN', 'VV', 'VA', 'SL')) or t.tag == 'MAG')
            and t.form not in STOP}


def clean(text):
    return FILLER.sub('', text.strip()).strip()


def sentence_parts(text):
    return list(analyzer().split_into_sents(text, return_tokens=True))


def source_frames(source, chapters, check):
    frames = []
    for chapter in chapters:
        check()
        owned_ids = set(chapter['owned_segment_ids'])
        rows = [r for r in source.segments if r.id in owned_ids]
        text, starts, ends = '', [], []
        for row in rows:
            if text: text += ' '
            starts.append(len(text)); text += row.text; ends.append(len(text))
        for sentence in sentence_parts(text):
            check()
            assert text[sentence.start:sentence.end] == sentence.text
            first, last = bisect_right(ends, sentence.start), bisect_left(starts, sentence.end)
            raw = clean(sentence.text)
            if not raw: continue
            if raw.endswith(('?', '？')): continue
            tokens = sentence.tokens
            finite = any(t.tag == 'EF' for t in tokens)
            if finite and re.search(r'(?:까요|습니까|나요|까|니)[.?]?$', raw): continue
            scoped = bool(SCOPE.search(raw) and any(t.tag == 'EC' and t.form.endswith('면') for t in tokens))
            important = bool(CRITICAL.search(raw)) or scoped
            if not important and (META.search(raw) or DEPENDENT.search(raw)): continue
            if len(content(raw)) < 2 and not important: continue
            frame = dict(id=f's{len(frames)+1:05}', text=raw,
                         source_ids=[r.id for r in rows[first:last]],
                         chapter_ids=[chapter['id']], critical=important, nominal=not finite,
                         scope=scoped,
                         position=len(frames))
            if finite and not raw.endswith(('.', '!', '。', '！')): frame['text'] += '.'
            if not frame['source_ids']: fail('SUMMARY_COVERAGE_INVALID', '요약 근거를 실제 자막에 연결하지 못했습니다.')
            frames.append(frame)
            if len(frames) > 20000: fail('SUMMARY_LIMIT', '전체 요약의 처리 단위 한도를 초과했습니다.')
    # A repeated source statement is represented once with all real owners.
    unique = {}
    for frame in frames:
        key = ' '.join(frame['text'].split())
        if key not in unique: unique[key] = frame
        else:
            for field in ('source_ids', 'chapter_ids'):
                unique[key][field] = list(dict.fromkeys(unique[key][field]+frame[field]))
    return list(unique.values())


def cosine(a, b):
    return sum(a[t]*b.get(t, 0) for t in a) / (
        math.sqrt(sum(x*x for x in a.values())) * math.sqrt(sum(x*x for x in b.values())) or 1)


def rank(records, title, policy=POLICY):
    words = [content(r['text']) for r in records]
    count = Counter(t for row in words for t in row)
    n = len(records)
    idf = {t: math.log(1+n/(1+v)) for t, v in count.items()}
    vectors = [{t: idf[t] for t in row} for row in words]
    query = {t: idf.get(t, 1) for t in content(title)}
    center = {t: v/n*idf[t] for t, v in count.items()}
    scores = []
    for row, vector in zip(records, vectors):
        text = row['text']; related = cosine(vector, query)
        definition = bool(re.search(r'다는 것은|란 |이란 |정의|의미|상태라고', text))
        method = bool(re.search(r'수칙|방법|절차|실천', title) and IMPERATIVE.search(text))
        score = (policy.title_weight*related+(1-policy.title_weight)*cosine(vector, center)
                 + .5*related*definition + .15*bool(re.search(r'중요|필요|따라서|해야', text)) + .25*method)
        scores.append(score/max(1, len(text)/100)**.5)
    chosen = []
    for _ in range(min(policy.candidates_per_chapter, n)):
        best = max((i for i in range(n) if i not in chosen), key=lambda i:
            scores[i]-policy.redundancy_penalty*max((cosine(vectors[i], vectors[j]) for j in chosen), default=0))
        chosen.append(best)
    return [records[i] for i in chosen]


def conjoin(left, right):
    """Change only the final inflection of the left sentence to parallel '-고'."""
    text = left.rstrip('.!。！ ')
    tokens = analyzer().tokenize(text)
    final = next((i for i in range(len(tokens)-1, -1, -1) if tokens[i].tag == 'EF'), None)
    if final is None or any(t.tag not in ('SF',) for t in tokens[final+1:]): return None
    start = text.rfind(' ', 0, tokens[final].start)+1
    tail = [t for t in tokens[:final] if t.start >= start]
    if not tail: return None
    ending = analyzer().join([(t.form, t.tag) for t in tail]+[('고', 'EC')], lm_search=False)
    return text[:start]+ending+', '+right


def assemble(selected, topic, chapters, policy=POLICY, *, source_chars=0):
    """Factual bodies are selected originals, with mechanical inflection only."""
    selected = sorted({r['id']: r for r in selected}.values(), key=lambda r: r['position'])
    details = []
    for chapter in chapters:
        owned = [r for r in selected if chapter['id'] in r['chapter_ids']
                 and not any(r['id'] in d['records'] for d in details)]
        actions, statements = [], []
        for record in owned:
            (actions if IMPERATIVE.search(record['text']) else statements).append(record)
        for record in statements:
            details.append(dict(text=record['text'], records=[record['id']],
                                source_ids=list(record['source_ids']), chapter_ids=list(record['chapter_ids']), clauses=1))
        if actions:
            scope = next((r for r in statements if r.get('scope')), None)
            if scope:
                # Keep the condition attached to the original quoted instructions.
                details = [d for d in details if scope['id'] not in d['records']]
                actions.insert(0, scope)
            quotes = ['“'+ORDINAL.sub('', r['text']).rstrip('.!。！ ')+'”' for r in actions]
            details.append(dict(text=', '.join(quotes)+' 등의 실천 수칙을 안내합니다.',
                                records=[r['id'] for r in actions],
                                source_ids=list(dict.fromkeys(s for r in actions for s in r['source_ids'])),
                                chapter_ids=list(dict.fromkeys(s for r in actions for s in r['chapter_ids'])), clauses=1))
    n = len(chapters)
    upper = 4 if n <= 3 else 6 if n <= 6 else 8 if n <= 10 else 10
    if source_chars > 4500: upper = min(10, upper+2)
    while len(details)+1 > upper:
        candidates = []
        for i in range(len(details)-1):
            a, b = details[i:i+2]
            if a['clauses']+b['clauses'] > policy.max_joined_clauses: continue
            joined = conjoin(a['text'], b['text'])
            if joined and len(joined) <= policy.max_sentence_chars:
                candidates.append((len(set(a['chapter_ids']) & set(b['chapter_ids'])),
                                   cosine({t: 1 for t in content(a['text'])}, {t: 1 for t in content(b['text'])}), -len(joined), i, joined))
        if not candidates:
            if len(details)+1 <= 10: break
            fail('SUMMARY_LIMIT', '핵심 원문을 보존하면서 전체 요약을 10문장 안에 구성하지 못했습니다.')
        *_, index, joined = max(candidates)
        a, b = details[index:index+2]
        details[index:index+2] = [dict(text=joined, clauses=a['clauses']+b['clauses'],
            records=a['records']+b['records'], source_ids=list(dict.fromkeys(a['source_ids']+b['source_ids'])),
            chapter_ids=list(dict.fromkeys(a['chapter_ids']+b['chapter_ids'])))]
    if len(details) < 2:
        fail('SUMMARY_INCOMPLETE', '3문장의 전체 요약을 뒷받침할 서로 다른 원문 내용이 부족합니다.')
    all_ids = list(dict.fromkeys(s for r in selected for s in r['source_ids']))
    particle = '을' if topic and '가' <= topic[-1] <= '힣' and (ord(topic[-1])-0xAC00)%28 else '를'
    introduction = dict(text=f'이 강의는 {topic}{particle} 다룹니다.', evidence_ids=all_ids)
    claims = [introduction]+[dict(text=d['text'], evidence_ids=d['source_ids']) for d in details]
    represented = {c for d in details for c in d['chapter_ids']}
    if represented != {c['id'] for c in chapters}:
        fail('SUMMARY_CHAPTER_OMITTED', '전체 요약에 반영되지 않은 목차가 있습니다.')
    return claims
