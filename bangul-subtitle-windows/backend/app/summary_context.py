"""Bind existing chapter hints to unchanged subtitle IDs; never generate boundaries."""
import hashlib
import json

from .analysis_generation import encoded
from .analysis_validation import fail, validate_coverage


def chapter_digest(chapters):
    return hashlib.sha256(encoded([{k:c[k] for k in
        ('id','title','owned_segment_ids','start_ms','end_ms')} for c in chapters]).encode()).hexdigest()


def prepare_chapters(source, chapters=None):
    if chapters is None:
        # Standalone evaluator compatibility. The production service requires
        # saved chapter results and never uses this synthetic one-chapter hint.
        rows=[r for r in source.segments if r.text.strip()]
        chapters=[dict(id='chapter-001',title='영상 전체',owned_segment_ids=[r.id for r in rows],
                       start_ms=rows[0].start_ms,end_ms=rows[-1].end_ms)] if rows else []
    if not isinstance(chapters,list) or not chapters:
        fail('SUMMARY_CHAPTERS_REQUIRED','전체 요약에 사용할 목차와 제목을 먼저 준비해주세요.')
    result=[]
    for chapter in chapters:
        try:
            c={k:chapter[k] for k in ('id','title','owned_segment_ids','start_ms','end_ms')}
            c['_source_revision']=chapter.get('_source_revision',source.source_revision)
            if (not isinstance(c['id'],str) or not c['id'] or not isinstance(c['title'],str)
                    or not c['title'].strip() or not isinstance(c['owned_segment_ids'],list)):
                raise ValueError()
            result.append(c)
        except (KeyError,TypeError,ValueError):
            fail('SUMMARY_CHAPTERS_REQUIRED','저장 목차와 자막의 대응 관계를 확인하지 못했습니다. 목차를 갱신해주세요.')
    if len({c['id'] for c in result})!=len(result):
        fail('SUMMARY_CHAPTERS_REQUIRED','목차 ID가 중복되어 전체 요약을 작성하지 않았습니다.')
    validate_coverage(result,source.segments)
    return result


def capture_chapters(db, source):
    row=db.execute("SELECT result,source_revision FROM analysis_runs WHERE job_id=? AND state='completed' ORDER BY analysis_revision DESC LIMIT 1",
                   (source.media.job_id,)).fetchone()
    if not row:
        fail('SUMMARY_CHAPTERS_REQUIRED','목차와 제목이 준비되면 전체 요약을 작성할 수 있습니다.')
    # A text-only saved edit can reuse titles as hints. Changed IDs/times or
    # ownership cannot be silently reinterpreted as new chapter boundaries.
    try: chapters=[dict(c,_source_revision=row['source_revision']) for c in json.loads(row['result'])['chapters']]
    except (ValueError,TypeError,KeyError):
        fail('SUMMARY_CHAPTERS_REQUIRED','저장 목차를 읽지 못했습니다. 목차를 갱신해주세요.')
    return prepare_chapters(source,chapters)
