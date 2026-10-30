"""
subtitle_reflow_preview.py - 검토 화면 '자막 자동 정리'의 미리보기. 현재 초안을 다시 묶은 결과를 저장 없이 돌려준다.

전체 흐름에서의 위치:
  POST /api/videos/{id}/reflow (video_routes) → preview_reflow() → 화면이 미리보기를 보여 주고,
  사용자가 '확인하고 초안에 적용'하면 초안이 되며, 저장은 일반 구조 편집 저장(revision 충돌 검사)을 거친다.

원리:
  1. store.preview 로 화면 초안(items)을 검증된 자막 행으로 만든다(revision 이 다르면 거부).
  2. 초안 행 중 인식 원본과 시작·끝·문구가 정확히 같은 행에만 원본 단어 시각을 붙인다
     (사용자가 고친 행은 단어 시각을 믿을 수 없으므로 통째로 다룬다).
  3. readable_regroup 으로 다시 묶고, 바뀌지 않은 행은 원래 ID 를, 새로 생긴 행은 draft: ID 를 준다.
     source_ids 로 불변 원본과의 연결을 이어 간다(원본 비교 화면이 쓴다).

의존:
    subtitle_reflow - readable_regroup
    store           - preview, connection
"""
import json
import uuid

from .errors import DomainError
from .subtitle_reflow import readable_regroup

MAX_PREVIEW_CHARS = 1_000_000   # 한 번에 정리할 수 있는 자막 총 글자 수(경험적으로 정한 상한)


def preview_reflow(store, job_id, revision, items, mode='adaptive'):
    """초안 자막을 다시 묶은 미리보기 {'revision', 'segments', 'report', 'note'} 를 돌려준다.

    입력: revision - 화면이 보고 있는 저장 revision, items - 화면 초안 전체, mode - 'adaptive'·'auto'
    출력: segments 각 행에 _changed(새로 묶였는지)·source_ids·sequence 를 붙인다. DB 에는 쓰지 않는다.
    """
    # ── 1. 초안 검증과 원본 단어 시각 붙이기 ──
    rows = store.preview(job_id, revision, [], segments=items)
    if sum(len(row['saved_text']) for row in rows) > MAX_PREVIEW_CHARS:
        raise DomainError('한 번에 정리할 수 있는 자막 분량을 초과했습니다.')
    with store.connection() as db:
        job = db.execute('SELECT duration FROM jobs WHERE id=?', (job_id,)).fetchone()
        original = db.execute('SELECT content FROM recognition_originals WHERE job_id=?', (job_id,)).fetchone()
    raw = json.loads(original['content']) if original else []
    timed = {(segment['start'], segment['end'], segment['text']): segment.get('words')
             for segment in raw if segment.get('words')}
    sources = []
    for row in rows:
        cue = dict(start=row['start'], end=row['end'], text=row['saved_text'])
        words = timed.get((cue['start'], cue['end'], cue['text']))
        if words:
            cue['words'] = words
        sources.append(cue)
    source_keys = {(source['start'], source['end'], source['text']): index
                   for index, source in enumerate(sources)}

    # ── 2. 다시 묶기 ──
    report = {}
    cues, _, note = readable_regroup(sources, job['duration'], report, mode=mode)

    # ── 3. 화면 행으로 되돌리기 ──
    output = []
    for number, cue in enumerate(cues, 1):
        key = (cue['start'], cue['end'], cue['text'])
        spans = cue.get('source_spans')
        if spans is None:
            # 바뀌지 않은 원본은 순서대로 나오므로 정확한 시각·문구로 찾는다.
            indices = [source_keys[key]]
        else:
            indices = list(dict.fromkeys(span['source_index'] for span in spans))
        first = sources[indices[0]]
        same = len(indices) == 1 and key == (first['start'], first['end'], first['text'])
        owners = list(dict.fromkeys(owner for index in indices
                                    for owner in rows[index].get('source_ids', [rows[index]['id']])))
        if same:
            item = dict(rows[indices[0]])
        else:
            item = dict(id='draft:' + uuid.uuid4().hex,
                        original_text=' '.join(rows[index]['original_text'] for index in indices))
        item.update(sequence=number, start=cue['start'], end=cue['end'], saved_text=cue['text'],
                    source_ids=owners, _changed=not same)
        output.append(item)
    return dict(revision=revision, segments=output, report=report,
                note=note or '현재 자막은 추가 정리가 필요하지 않습니다.')
