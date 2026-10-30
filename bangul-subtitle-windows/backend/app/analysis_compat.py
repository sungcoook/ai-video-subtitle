"""Validate one canonical result and project native-v1 or single-video km101."""
import json
import time
from pathlib import PurePath

from .analysis_schema import (KM101Result, ChapterOnlyProjection, render_original_scripts, render_saved_scripts,
                              snapshot_hash, source_hash, validate_source)
from .analysis_validation import (Topic, closed, partition, validate_coverage, validate_summary,
                                  check_evidence, fail)


def _validate_v2(result, source):
    source=validate_source(source,require_text=True)
    if (type(result.get('schema_version')) is not int or result['schema_version'] != 2
            or result.get('snapshot_hash') != snapshot_hash(source)
            or result.get('input_hash') != source_hash(source.segments)
            or result.get('source_revision') != source.source_revision
            or result.get('media') != source.media.model_dump(mode='json',exclude={'job_id'})):
        fail('RESULT_SOURCE_MISMATCH','분석 결과와 고정 입력이 일치하지 않습니다.')
    chapters=result.get('chapters')
    if not isinstance(chapters,list) or not chapters:
        fail('RESULT_INVALID','목차 결과를 확인하지 못했습니다.')
    rows={s.id:s for s in source.segments}
    for index,chapter in enumerate(chapters,1):
        if chapter.get('id') != f'chapter-{index:03}':
            fail('RESULT_INVALID','목차 ID 순서가 올바르지 않습니다.')
        try:
            owned=tuple(rows[sid] for sid in chapter['owned_segment_ids'])
            raw={key:chapter[key] for key in Topic.model_fields}
            raw['key_facts']=[{k:v for k,v in f.items() if k!='id'} for f in raw['key_facts']]
            checked=partition({'chapters':[raw]},owned)[0]
        except (KeyError,TypeError,AttributeError):
            fail('RESULT_INVALID','목차 소유 범위를 확인하지 못했습니다.')
        for key in ('summary','start_ms','end_ms','source_segment_ids','subtopics'):
            if checked[key] != chapter.get(key):
                fail('RESULT_INVALID','목차 문구·시간·근거 대응이 일치하지 않습니다.')
        for fi,fact in enumerate(chapter['key_facts'],1):
            if fact.get('id') != f'{chapter["id"]}-fact-{fi:02}':
                fail('RESULT_INVALID','핵심 사실 ID 순서가 올바르지 않습니다.')
    validate_coverage(chapters,source.segments)
    summary=validate_summary({'claims':result.get('summary_evidence'),'keywords':result.get('keywords')},chapters,source.segments)
    if result.get('summary') != ' '.join(c.text for c in summary.claims):
        fail('RESULT_INVALID','전체 요약과 문장 근거가 일치하지 않습니다.')
    if not isinstance(result.get('keywords'),list) or not 1<=len(result['keywords'])<=15:
        fail('RESULT_INVALID','키워드 결과를 확인하지 못했습니다.')
    for keyword in result['keywords']:check_evidence(keyword['text'],keyword['evidence_ids'],rows)
    return source


def validate_result(result, source):
    if result.get('schema_version') == 2:
        return _validate_v2(result, source)
    from .analysis_topics import validate_new_chapters
    from .analysis_generation import WholeSummary, korean, summary_conditions
    source=validate_source(source, require_text=True)
    if (type(result.get('schema_version')) is not int or result['schema_version'] not in (3, 4)
            or result.get('snapshot_hash') != snapshot_hash(source)
            or result.get('input_hash') != source_hash(source.segments)
            or result.get('source_revision') != source.source_revision
            or result.get('media') != source.media.model_dump(mode='json',exclude={'job_id'})):
        fail('RESULT_SOURCE_MISMATCH','분석 결과와 고정 입력이 일치하지 않습니다.')
    validate_new_chapters(result.get('chapters'), source)
    if result['schema_version'] == 4:
        if (result.get('analysis_kind') != 'chapters_only'
                or any(key in result for key in ('summary', 'summary_evidence', 'keywords', 'fact_coverage'))):
            fail('RESULT_INVALID', '목차 전용 결과에 요약 또는 키워드를 포함할 수 없습니다.')
        return source
    summary=closed(WholeSummary, dict(claims=result.get('summary_evidence')))
    rows={s.id:s for s in source.segments}
    for claim in summary.claims:
        check_evidence(claim.text, claim.evidence_ids, rows)
        korean(claim.text, [rows[sid] for sid in claim.evidence_ids])
        summary_conditions(claim.text, [rows[sid] for sid in claim.evidence_ids])
    if result.get('summary') != ' '.join(c.text for c in summary.claims):
        fail('RESULT_INVALID','전체 요약과 원문 근거가 일치하지 않습니다.')
    keywords=result.get('keywords')
    if not isinstance(keywords,list) or not 1 <= len(keywords) <= 15:
        fail('RESULT_INVALID','키워드 형식이 올바르지 않습니다.')
    for word in keywords:
        check_evidence(word['text'],word['evidence_ids'],rows)
        if not any(word['text'] in rows[sid].text for sid in word['evidence_ids']):
            fail('UNSUPPORTED_KEYWORD','키워드가 원문에 없습니다.')
    return source


def assemble(source,payload,run,identity,metrics):
    result=dict(payload,schema_version=4 if payload.get('analysis_kind') == 'chapters_only' else 3,
        analysis_id=run['id'],analysis_revision=run['analysis_revision'],
        source_revision=source.source_revision,input_hash=source_hash(source.segments),
        request_id=run['request_id'],pipeline=run['pipeline'],provenance=identity,execution=metrics,
        media=source.media.model_dump(mode='json',exclude={'job_id'}),
        review_status='automatic_draft',created_at=time.time())
    validate_result(result,source)
    return result


def native_v1(result):
    # A breaking field removal is explicitly versioned; never mislabel it v1.
    if result.get('schema_version') in (3, 4):return result
    if result.get('schema_version')==1:return result
    if result.get('schema_version') not in (2,3):
        fail('SCHEMA_UPGRADE_REQUIRED','지원하지 않는 분석 결과 버전입니다.')
    fields=('analysis_id','analysis_revision','source_revision','input_hash','media',
            'summary','provenance','execution','created_at','review_status')
    chapter_fields=('id','title','summary','start_ms','end_ms','source_segment_ids')
    return dict(schema_version=1,pipeline=result['pipeline'],
                **{key:result[key] for key in fields},
                chapters=[{key:chapter[key] for key in chapter_fields} for chapter in result['chapters']])


def km101(result, source):
    if result.get('schema_version') not in (2,3,4):
        fail('SCHEMA_UPGRADE_REQUIRED','AI 분석 JSON을 받으려면 목차를 갱신해주세요.')
    source=validate_result(result,source)
    original_srt,original_full=render_original_scripts(source)
    saved_srt,saved_full=render_saved_scripts(source)
    def clock(ms):
        seconds,milli=divmod(ms,1000);minutes,seconds=divmod(seconds,60);hours,minutes=divmod(minutes,60)
        return f'{hours:02}:{minutes:02}:{seconds:02},{milli:03}'
    contents=[];timeline=[]
    for chapter in result['chapters']:
        subtitles=[item['text'] for item in chapter['subtopics']] if result['schema_version']==2 else [chapter['title']]
        contents.append(dict(main_title=chapter['title'],subtitle=subtitles))
        entry=dict(timeline_title=chapter['title'],timeline_subtitle=subtitles,
            timeline_start=clock(chapter['start_ms']),timeline_end=clock(chapter['end_ms']))
        if result['schema_version']==2:entry['timeline_summary']=chapter['summary']
        timeline.append(entry)
    local=dict(contents_text=contents,timeline_text=timeline,input_key=source.media.job_id,
        input_name=PurePath(source.media.filename).stem,timestamp_script=original_srt,
        timestamp_script_correction=saved_srt,full_script=original_full,full_script_correction=saved_full)
    if result['schema_version'] == 4:
        value=dict(schema_version=4,analysis_kind='chapters_only',error_message='',local=[local])
        return closed(ChapterOnlyProjection,value).model_dump(mode='json',exclude_none=True)
    tags=[item['text'] for item in result['keywords']]
    value=dict(tag_all_text=tags,summary_all_text=result['summary'],error_message='',local=[dict(
        contents_text=contents,timeline_text=timeline,input_key=source.media.job_id,
        input_name=PurePath(source.media.filename).stem,tag_text=tags,timestamp_script=original_srt,
        timestamp_script_correction=saved_srt,full_script=original_full,
        full_script_correction=saved_full,summary=result['summary'])])
    return KM101Result.model_validate_json(json.dumps(value,ensure_ascii=False),strict=True).model_dump(mode='json',exclude_none=True)


def saved_km101(db,result):
    if result.get('schema_version') not in (2,3,4):
        fail('SCHEMA_UPGRADE_REQUIRED','AI 분석 JSON을 받으려면 목차를 갱신해주세요.')
    row=db.execute('SELECT source_snapshot FROM analysis_requests WHERE id=?',(result['request_id'],)).fetchone()
    if row is None:fail('SNAPSHOT_INVALID','분석 기준 입력을 찾을 수 없습니다. 다시 생성해주세요.')
    return km101(result,validate_source(row['source_snapshot']))
