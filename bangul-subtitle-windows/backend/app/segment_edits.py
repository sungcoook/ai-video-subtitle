"""Validated revision overlays; never rewrite immutable AI segment rows."""
import math
import re


def current_segments(db, job_id):
    latest = db.execute('SELECT content FROM revisions WHERE job_id=? ORDER BY revision DESC LIMIT 1', (job_id,)).fetchone()
    if latest:
        import json
        rows = json.loads(latest['content'])
        if rows and all('source_ids' in row for row in rows):
            return rows
    return [dict(row) for row in db.execute('SELECT * FROM segments WHERE job_id=? ORDER BY sequence', (job_id,))]


def normalize_structure(db, job, items):
    from .errors import DomainError
    from .store import normalize_changes, timestamp
    baseline = {r['id']: dict(r) for r in db.execute('SELECT * FROM segments WHERE job_id=?', (job['id'],))}
    current = {r['id']: r for r in current_segments(db, job['id'])}
    if not items or len(items) > 100000:
        raise DomainError('자막 구간은 1개 이상 100,000개 이하이어야 합니다.')
    seen, rows, frontier = set(), [], None
    for index, item in enumerate(items, 1):
        sid, start, end = item['id'], item['start'], item['end']
        if sid in seen or (sid not in current and not re.fullmatch(r'draft:[a-f0-9]{32}', sid)):
            raise DomainError('중복되거나 유효하지 않은 편집 구간 ID입니다.')
        seen.add(sid)
        if (any(isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v) for v in (start, end))
                or start < 0 or start >= end
                or (job['duration'] > 0 and end > job['duration'] + .000001)):
            raise DomainError('시간 역전·겹침·0초 구간 또는 영상 길이 초과를 확인해주세요.')
        if frontier:
            other, number = frontier
            overlap_start, overlap_end = max(start, other['start']), min(end, other['end'])
            if overlap_end-overlap_start > .000001:
                stamp = lambda value: timestamp(value).replace(',', '.')
                raise DomainError(f"{number:03}번 자막 ({stamp(other['start'])} ~ {stamp(other['end'])})과 "
                                  f"{index:03}번 자막 ({stamp(start)} ~ {stamp(end)})이 "
                                  f"{stamp(overlap_start)} ~ {stamp(overlap_end)} 구간에서 "
                                  f"{overlap_end-overlap_start:.3f}초 겹쳐 저장할 수 없습니다.")
        if rows and start < rows[-1]['start']:
            raise DomainError(f'{index:03}번 자막의 시작 시각이 앞선 자막보다 이릅니다. 자막 순서를 확인해주세요.')
        sources = item['source_ids']
        if len(set(sources)) != len(sources) or any(s not in baseline for s in sources):
            raise DomainError('AI 원본 구간의 출처가 유효하지 않습니다.')
        if frontier is None or end > frontier[0]['end']:
            frontier = (item, index)
        text = normalize_changes([{'id': sid}], [{'id': sid, 'text': item['text']}])[sid]
        rows.append(dict(id=sid, job_id=job['id'], sequence=index, start=start, end=end,
                         original_text=' '.join(baseline[s]['original_text'] for s in sources),
                         saved_text=text, source_ids=sources))
    return rows
