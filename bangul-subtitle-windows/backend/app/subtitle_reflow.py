"""Bounded cue reconstruction from exact source spans and measured speech times.

Model segments are recognition units, not a promise of readable display cues.
Unknown speaker identity is recorded, not invented. Explicit boundaries win.
"""
import bisect
import math
import re
import traceback
from copy import deepcopy

from . import sentence_segmentation as language
from .adaptive_segmentation import (metrics, source_digest, validate_candidate,
                                    validate_timeline, _dialogue_marker, _language)

POLICY = 'readable-cues-v2'
MAX_SECONDS = 8.0
MAX_CHARS = 48
MAX_BLOCK_CHARS = 1200
LONG_PAUSE = 1.2
READING_CPS = 18  # Existing review UI threshold; 12 remains a soft preference.
COUNT = re.compile(r'^(?:하나|둘|셋|넷|다섯|여섯|일|이|삼|사|오|육|칠|팔|구|십|\d+)[.!?,…]*$')
RESPONSE = re.compile(r'^(?:네|예|아니요|아뇨|맞아요|그렇죠|그렇군요|감사합니다|고맙습니다)[.!?。！？…]*$')
TERMINAL = re.compile(r'[.!?。！？]["\'”’)]*\s*$')
DEPENDENT = re.compile(r'^(?:것|수|줄|바|때|데|듯|만큼|뿐|중|있습니다|없습니다|않습니다)(?:\s|[.!?,]|$)')


def quality(cues):
    durations = [float(s['end']-s['start']) for s in cues]
    return dict(count=len(cues), short_under_1s=sum(d<1 for d in durations),
                at_most_two_words=sum(len(s['text'].split())<=2 for s in cues),
                long_over_8s=sum(d>MAX_SECONDS+.001 for d in durations),
                long_over_48chars=sum(len(s['text'])>MAX_CHARS for s in cues),
                high_reading_speed=sum(metrics(s)['cps']>READING_CPS and len(s['text'])>=10 for s in cues),
                peak_cps=max((metrics(s)['cps'] for s in cues),default=0))


def _speaker_boundary(left, right):
    a,b=left.get('speaker_id'),right.get('speaker_id')
    return bool((a or b) and a!=b)


def _hard_boundary(left, right):
    return (right['start']-left['end']>=LONG_PAUSE or _speaker_boundary(left,right)
            or _dialogue_marker(left['text']) or _dialogue_marker(right['text'])
            or bool(RESPONSE.fullmatch(left['text'].strip()) or RESPONSE.fullmatch(right['text'].strip())))


def _countdown_indices(sources):
    protected=set();run=[]
    for i,s in enumerate(sources):
        parts=s['text'].strip().split(maxsplit=1)
        matches=bool(parts and COUNT.fullmatch(parts[0]) and
                     (len(parts)==1 or re.fullmatch(r'(?:시작|출발|끝)[.!?…]*',parts[1])))
        if not matches or (run and (s['start']-sources[run[-1]]['end']>=LONG_PAUSE
                                   or _speaker_boundary(sources[run[-1]],s))):
            if len(run)>=3:protected.update(run)
            run=[]
        if matches:run.append(i)
    if len(run)>=3:protected.update(run)
    return protected


def fragmented_indices(sources, mode='auto'):
    """Detect a repeated pattern, not isolated legitimate one-word responses."""
    count=4
    result=set();protected=_countdown_indices(sources)
    for begin in range(max(0,len(sources)-count+1)):
        items=sources[begin:begin+count]
        if any(i in protected for i in range(begin,begin+count)):
            continue
        if any(_hard_boundary(a,b) or b['start']-a['end']>.6 for a,b in zip(items,items[1:])):
            continue
        small=sum(len(s['text'].split())<=2 and len(s['text'])<=16 for s in items)
        durations=sorted(s['end']-s['start'] for s in items)
        required=math.ceil(count*.75)
        if small>=required and durations[len(durations)//2]<1.8:
            result.update(range(begin,begin+count))
    return result


def _atoms(source, index):
    # Native alignment can assign a token a point rather than an interval.
    # It cannot stand alone: attach its exact text to an adjacent timed unit.
    measured=[];pending=[];last=source['start'];valid=True
    for word in source.get('words') or []:
        a,b=word['start'],word['end']
        if not(math.isfinite(a) and math.isfinite(b) and source['start']<=a<=b<=source['end'] and a>=last):
            valid=False;break
        last=b
        if a==b:
            if measured and not pending and a-measured[-1]['end']<LONG_PAUSE:
                measured[-1]['word']+=word['word'];measured[-1]['end']=b
            else:pending.append(word)
        else:
            item=dict(word)
            if pending:
                item['word']=''.join(w['word'] for w in pending)+item['word']
                item['start']=pending[0]['start'];pending=[]
            measured.append(item)
    aligned={**source,'words':measured if valid and not pending else []}
    text,units,modes=language._units([aligned])
    # _units may strip outer whitespace. Never accept that as a text edit.
    if modes!={'word'} or text!=source['text']:
        return [dict(start=source['start'],end=source['end'],text=source['text'],
                     source=index,lo=0,hi=len(source['text']))]
    result=[];lo=0
    for unit in units:
        hi=unit['hi']
        result.append(dict(start=unit['start'],end=unit['end'],text=text[lo:hi],
                           source=index,lo=lo,hi=hi))
        lo=hi
    result[0]['start']=source['start'];result[-1]['end']=source['end']
    return result


def _cue(atoms, sources):
    spans=[]
    for atom in atoms:
        if spans and spans[-1]['source_index']==atom['source'] and spans[-1]['char_end']==atom['lo']:
            spans[-1]['char_end']=atom['hi']
        else:spans.append(dict(source_index=atom['source'],char_start=atom['lo'],char_end=atom['hi']))
    text=' '.join(sources[s['source_index']]['text'][s['char_start']:s['char_end']] for s in spans)
    return dict(start=atoms[0]['start'],end=atoms[-1]['end'],text=text,source_spans=spans)


def _boundaries(atoms, analyzer):
    text='';ends=[]
    for i,atom in enumerate(atoms):
        if i and atom['source']!=atoms[i-1]['source']:text+=' '
        text+=atom['text'];ends.append(len(text))
    sentence_ends,tokens=_language(text,analyzer)
    tokens=sorted(tokens,key=lambda t:t.end)
    token_ends=[t.end for t in tokens]
    boundaries=[]
    for i,left in enumerate(atoms[:-1]):
        right=atoms[i+1];pos=bisect.bisect_right(token_ends,ends[i])-1
        while pos>=0 and tokens[pos].tag.startswith(('SF','SP','SS','SE','SO','SW','W_')):pos-=1
        tag=tokens[pos].tag if pos>=0 else ''
        terminal=bool(TERMINAL.search(left['text']) or tag.startswith('EF'))
        score=-5.0 if terminal else -2.0 if tag.startswith('EC') else 0.0
        if tag.startswith(('ETM','MM','JKG')):score+=4
        if DEPENDENT.match(right['text'].strip()):score+=4
        gap=right['start']-left['end']
        if gap>=.35:score-=2
        elif gap>=.15:score-=.5
        if ends[i] in sentence_ends and terminal:score-=1
        protected=language._protected(left['text'],right['text'])
        # Keep modifiers and Korean auxiliary negation attached to their phrase.
        if tag.startswith(('MM','ETM')) or left['text'].strip() in ('바로','아주','매우','상당히'):
            protected=True
        if (re.search(r'(?:지|수)\s*$',left['text'])
                and re.match(r'^(?:않|못하|있|없)',right['text'].strip())):protected=True
        hard=gap>=LONG_PAUSE
        boundaries.append(dict(cost=score,terminal=terminal,protected=protected and not hard,hard=hard))
    return boundaries


def _partition(atoms, sources, analyzer, reading_limit):
    if len(atoms)==1:return [_cue(atoms,sources)]
    boundaries=_boundaries(atoms,analyzer)
    n=len(atoms);cost=[float('inf')]*(n+1);previous=[None]*(n+1);cost[0]=0
    for end in range(1,n+1):
        for begin in range(end-1,max(-1,end-129),-1):
            if end-begin>1 and any(b['hard'] for b in boundaries[begin:end-1]):break
            cue=_cue(atoms[begin:end],sources)
            duration=cue['end']-cue['start'];chars=len(cue['text'])
            if end-begin>1 and (duration>MAX_SECONDS+.001 or chars>MAX_CHARS):
                if not all(b['protected'] for b in boundaries[begin:end-1]):break
            if begin and boundaries[begin-1]['protected']:continue
            if end<n and boundaries[end-1]['protected']:continue
            if not math.isfinite(cost[begin]):continue
            cps=chars/duration
            if cps>reading_limit:continue
            value=1.5+.1*(duration-4)**2
            if duration<1:value+=12+8*(1-duration)
            elif duration<2:value+=2*(2-duration)
            if len(cue['text'].split())<=2 and chars<12:value+=5
            value+=max(0,12-chars)*.2+max(0,(chars-36)/12)**2
            value+=max(0,(cps-12)/4)**2*3
            # A source without trustworthy word times is an indivisible atom.
            if duration>MAX_SECONDS or chars>MAX_CHARS:value+=20
            if end<n:value+=boundaries[end-1]['cost']
            value+=sum(4 for boundary in boundaries[begin:end-1] if boundary['terminal'])
            candidate=cost[begin]+value
            if candidate<cost[end]:cost[end]=candidate;previous[end]=begin
    if previous[n] is None:raise ValueError('No protected timed partition')
    ranges=[];end=n
    while end:
        begin=previous[end];ranges.append((begin,end));end=begin
    return [_cue(atoms[a:b],sources) for a,b in reversed(ranges)]


def _coverage(sources):
    return [{**s,'source_spans':[dict(source_index=i,char_start=0,char_end=len(s['text']))]}
            for i,s in enumerate(sources)]


def readable_regroup(sources, duration=None, report=None, *, mode='adaptive', analyzer=None):
    validate_timeline(sources,duration)
    fragments=fragmented_indices(sources,mode)
    countdown=_countdown_indices(sources)
    selected=set(fragments)
    for i,s in enumerate(sources):
        m=metrics(s)
        if m['characters']>MAX_CHARS or m['duration']>MAX_SECONDS:
            selected.add(i)
        if mode=='adaptive' and m['cps']>12 and m['duration']<2 and i not in countdown:
            selected.add(i)
    # Bring an adjacent clause into a damaged run so a closing word is not orphaned.
    for i in sorted(selected.copy()):
        for neighbor in (i-1,i+1):
            if 0<=neighbor<len(sources) and neighbor not in countdown:
                a,b=sorted((i,neighbor))
                if (b-a==1 and not _hard_boundary(sources[a],sources[b])
                        and sources[b]['start']-sources[a]['end']<.35):selected.add(neighbor)
    selected-=countdown
    outputs=[];coverage=[];decisions=[];i=0
    while i<len(sources):
        if i not in selected:
            outputs.append(deepcopy(sources[i]));coverage.append(_coverage(sources[i:i+1])[0])
            coverage[-1]['source_spans'][0]['source_index']=i;i+=1;continue
        indices=[i];size=len(sources[i]['text']);j=i+1
        while (j<len(sources) and j in selected and not _hard_boundary(sources[j-1],sources[j])
               and size+len(sources[j]['text'])+1<=MAX_BLOCK_CHARS):
            # A long model segment with word alignment can be repaired locally.
            # Do not let an unsafe word in it reject many neighboring sentences.
            oversized=lambda s:s['end']-s['start']>MAX_SECONDS or len(s['text'])>MAX_CHARS
            if j-1 not in fragments and j not in fragments and (oversized(sources[j-1]) or oversized(sources[j])):break
            indices.append(j);size+=len(sources[j]['text'])+1;j+=1
        original=sources[i:j];reason='measured_boundaries_and_language';candidate=None;failure=None
        try:
            atoms=[atom for k in indices for atom in _atoms(sources[k],k)]
            # A singleton response or dialogue marker must not join neighboring speech.
            candidate=_partition(atoms,sources,analyzer,max(READING_CPS,quality(original)['peak_cps']+.5))
            validate_candidate(sources,indices,candidate,duration)
            validate_timeline(outputs[-1:]+candidate+sources[j:j+1],duration)
            before,after=quality(original),quality(candidate)
            if after['peak_cps']>max(READING_CPS,before['peak_cps']+.5):
                raise ValueError('Reading speed would worsen')
            if (after['long_over_8s']>before['long_over_8s']
                    or after['long_over_48chars']>before['long_over_48chars']
                    or max(s['end']-s['start'] for s in candidate)>max(MAX_SECONDS,max(s['end']-s['start'] for s in original))+.001
                    or max(len(s['text']) for s in candidate)>max(MAX_CHARS,max(len(s['text']) for s in original))):
                raise ValueError('Long subtitle limits would worsen')
        except Exception as exc:
            candidate=None;reason='kept_'+type(exc).__name__
            codes={'Reading speed would worsen':'READING_SPEED_REGRESSION',
                   'Long subtitle limits would worsen':'READABLE_LIMIT_REGRESSION'}
            failure=dict(type=type(exc).__name__,code=codes.get(str(exc),'CANDIDATE_REJECTED'),
                         frames=[dict(file=frame.filename.rsplit('\\',1)[-1].rsplit('/',1)[-1],line=frame.lineno,function=frame.name)
                                 for frame in traceback.extract_tb(exc.__traceback__)[-8:]])
        changed=bool(candidate and [(s['start'],s['end'],s['text']) for s in candidate]
                     !=[(s['start'],s['end'],s['text']) for s in original])
        if not changed:
            if candidate and (quality(original)['long_over_8s'] or quality(original)['long_over_48chars']):
                reason='reliable_word_times_or_safe_boundary_unavailable'
            outputs.extend(deepcopy(original))
            for k in indices:coverage.append({**sources[k],'source_spans':[dict(source_index=k,char_start=0,char_end=len(sources[k]['text']))]})
        else:outputs.extend(candidate);coverage.extend(candidate)
        action=('merge' if len(candidate)<len(original) else 'split' if len(candidate)>len(original) else 'reflow') if changed else 'keep'
        decisions.append(dict(source_indices=indices,action=action,reason=reason,
                before=[metrics(s) for s in original],after=[metrics(s) for s in candidate] if changed else [metrics(s) for s in original],
                outputs=[{k:s[k] for k in ('start','end','source_spans')} for s in candidate] if changed else []))
        if failure:decisions[-1]['error']=failure
        i=j
    validate_timeline(outputs,duration)
    if sources:validate_candidate(sources,list(range(len(sources))),coverage,duration)
    remaining=fragmented_indices(outputs,mode)
    before,after=quality(sources),quality(outputs)
    applied=sum(d['action']!='keep' for d in decisions)
    needs_review=bool(remaining or after['long_over_8s'] or after['long_over_48chars'] or after['high_reading_speed']
                      or any(d['reason'].startswith('kept_') for d in decisions))
    status='needs_review' if needs_review else 'adjusted' if applied else 'unchanged'
    audit=dict(version=2,policy=POLICY,mode=mode,source_digest=source_digest(sources),source_count=len(sources),
               viewing_quality='human_review_pending',text_integrity='exact_source_spans',duration_checked=duration is not None,
               point_word_times=sum(1 for s in sources for w in s.get('words',[]) if w['start']==w['end']),
               applied=applied,reviewed=len(decisions),status=status,needs_review=needs_review,
               fragmented_source_count=len(fragments),fragmented_output_count=len(remaining),
               before=before,after=after,decisions=decisions)
    if report is not None:report.update(audit)
    timing=(mode+'-reflow') if applied else (mode+'-original' if mode=='adaptive' else 'original')
    note=(f'자막 구간 {len(sources)}개 → {len(outputs)}개 · {applied}곳 재구성.' if applied else '')
    if needs_review:note+=' 안전하게 정리하지 못한 구간이 있어 원문과 시각을 확인해주세요.'
    return outputs,timing,note.strip() or None
