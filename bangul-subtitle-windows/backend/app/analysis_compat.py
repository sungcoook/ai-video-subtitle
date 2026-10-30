"""
analysis_compat.py - 목차 결과(schema v4)를 조립·검증하고 km101 호환 JSON으로 투영한다.

전체 흐름에서의 위치:
  Analyses._generate_result → assemble()   : analyze() 결과에 실행 정보를 붙여 저장할 결과를 만든다
  다운로드(analysis_routes, batch_download) → saved_km101() : 외부 시스템(km101) 형식 JSON

km101 v4 투영에는 대본·목차·시간 8개 필드만 있고 summary·tag 필드는 없다(ENGINEERING 7.1).
"""
import time
from pathlib import PurePath

from .analysis_schema import (ChapterOnlyProjection, render_original_scripts, render_saved_scripts,
                              snapshot_hash, source_hash, validate_source)
from .analysis_validation import closed, fail

SCHEMA_VERSION = 4  # 목차 전용 결과 형식. analysis_status.CURRENT_SCHEMA 와 같아야 한다.


def validate_result(result, source):
    """결과가 고정 입력(source)과 정확히 대응하는지 검증하고, 검증된 source 를 돌려준다.

    검사: 형식 버전, 입력 해시·revision·영상 정보 일치, 목차 ID·소유 범위·시각·제목 근거(validate_new_chapters),
          목차 전용 결과에 요약·키워드가 섞이지 않았는지.
    """
    from .analysis_topics import validate_new_chapters
    source = validate_source(source, require_text=True)
    if (type(result.get('schema_version')) is not int or result['schema_version'] != SCHEMA_VERSION
            or result.get('snapshot_hash') != snapshot_hash(source)
            or result.get('input_hash') != source_hash(source.segments)
            or result.get('source_revision') != source.source_revision
            or result.get('media') != source.media.model_dump(mode='json', exclude={'job_id'})):
        fail('RESULT_SOURCE_MISMATCH', '분석 결과와 고정 입력이 일치하지 않습니다.')
    validate_new_chapters(result.get('chapters'), source)
    if (result.get('analysis_kind') != 'chapters_only'
            or any(key in result for key in ('summary', 'summary_evidence', 'keywords', 'fact_coverage'))):
        fail('RESULT_INVALID', '목차 전용 결과에 요약 또는 키워드를 포함할 수 없습니다.')
    return source


def assemble(source, payload, run, identity, metrics):
    """analyze() 출력(payload)에 실행 ID·입력 해시·모델 신원·측정치를 붙여 저장할 결과를 만든다."""
    result = dict(payload, schema_version=SCHEMA_VERSION,
                  analysis_id=run['id'], analysis_revision=run['analysis_revision'],
                  source_revision=source.source_revision, input_hash=source_hash(source.segments),
                  request_id=run['request_id'], pipeline=run['pipeline'], provenance=identity, execution=metrics,
                  media=source.media.model_dump(mode='json', exclude={'job_id'}),
                  review_status='automatic_draft', created_at=time.time())
    validate_result(result, source)
    return result


def km101_clock(ms):
    """정수 ms → km101 형식 'HH:MM:SS,mmm'."""
    seconds, milli = divmod(ms, 1000)
    minutes, seconds = divmod(seconds, 60)
    hours, minutes = divmod(minutes, 60)
    return f'{hours:02}:{minutes:02}:{seconds:02},{milli:03}'


def km101(result, source):
    """결과와 고정 입력으로 km101 호환 JSON(목차 전용 v4)을 만든다.

    출력 local[0] 의 내용:
      contents_text / timeline_text : 목차 제목과 시작·끝 시각
      timestamp_script(_correction) : 원본 인식 / 저장 수정본 SRT 대본
      full_script(_correction)      : 시간 없는 전체 대본
    """
    if result.get('schema_version') != SCHEMA_VERSION:
        fail('SCHEMA_UPGRADE_REQUIRED', 'AI 분석 JSON을 받으려면 목차를 갱신해주세요.')
    source = validate_result(result, source)
    original_srt, original_full = render_original_scripts(source)
    saved_srt, saved_full = render_saved_scripts(source)
    contents, timeline = [], []
    for chapter in result['chapters']:
        subtitles = [chapter['title']]
        contents.append(dict(main_title=chapter['title'], subtitle=subtitles))
        timeline.append(dict(timeline_title=chapter['title'], timeline_subtitle=subtitles,
                             timeline_start=km101_clock(chapter['start_ms']),
                             timeline_end=km101_clock(chapter['end_ms'])))
    local = dict(contents_text=contents, timeline_text=timeline, input_key=source.media.job_id,
                 input_name=PurePath(source.media.filename).stem, timestamp_script=original_srt,
                 timestamp_script_correction=saved_srt, full_script=original_full,
                 full_script_correction=saved_full)
    value = dict(schema_version=SCHEMA_VERSION, analysis_kind='chapters_only', error_message='', local=[local])
    return closed(ChapterOnlyProjection, value).model_dump(mode='json', exclude_none=True)


def saved_km101(db, result):
    """DB에 저장된 결과의 고정 입력을 찾아 km101 JSON 을 만든다(다운로드용)."""
    if result.get('schema_version') != SCHEMA_VERSION:
        fail('SCHEMA_UPGRADE_REQUIRED', 'AI 분석 JSON을 받으려면 목차를 갱신해주세요.')
    row = db.execute('SELECT source_snapshot FROM analysis_requests WHERE id=?', (result['request_id'],)).fetchone()
    if row is None:
        fail('SNAPSHOT_INVALID', '분석 기준 입력을 찾을 수 없습니다. 다시 생성해주세요.')
    return km101(result, validate_source(row['source_snapshot']))
