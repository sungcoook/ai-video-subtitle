"""A revision-bound draft; saving still uses the ordinary structural edit route."""
import json
import uuid

from .errors import DomainError
from .subtitle_reflow import readable_regroup


def preview_reflow(store, job_id, revision, items, mode='adaptive'):
    rows=store.preview(job_id,revision,[],segments=items)
    if sum(len(r['saved_text']) for r in rows)>1_000_000:
        raise DomainError('한 번에 정리할 수 있는 자막 분량을 초과했습니다.')
    with store.connection() as db:
        job=db.execute('SELECT duration FROM jobs WHERE id=?',(job_id,)).fetchone()
        original=db.execute('SELECT content FROM recognition_originals WHERE job_id=?',(job_id,)).fetchone()
    raw=json.loads(original['content']) if original else []
    timed={(s['start'],s['end'],s['text']):s.get('words') for s in raw if s.get('words')}
    sources=[]
    for row in rows:
        cue=dict(start=row['start'],end=row['end'],text=row['saved_text'])
        words=timed.get((cue['start'],cue['end'],cue['text']))
        if words:cue['words']=words
        sources.append(cue)
    source_keys={(s['start'],s['end'],s['text']):i for i,s in enumerate(sources)}
    report={}
    cues,_,note=readable_regroup(sources,job['duration'],report,mode=mode)
    output=[]
    for number,cue in enumerate(cues,1):
        spans=cue.get('source_spans')
        if spans is None:
            # Unchanged sources are emitted in order; identify them by exact bounds/text.
            index=source_keys[(cue['start'],cue['end'],cue['text'])]
            indices=[index]
        else:indices=list(dict.fromkeys(s['source_index'] for s in spans))
        same=len(indices)==1 and (cue['start'],cue['end'],cue['text'])==(sources[indices[0]]['start'],sources[indices[0]]['end'],sources[indices[0]]['text'])
        owners=list(dict.fromkeys(owner for i in indices for owner in rows[i].get('source_ids',[rows[i]['id']])))
        item=dict(rows[indices[0]]) if same else dict(id='draft:'+uuid.uuid4().hex,
                original_text=' '.join(rows[i]['original_text'] for i in indices))
        item.update(sequence=number,start=cue['start'],end=cue['end'],saved_text=cue['text'],
                    source_ids=owners,_changed=not same)
        output.append(item)
    return dict(revision=revision,segments=output,report=report,note=note or '현재 자막은 추가 정리가 필요하지 않습니다.')
