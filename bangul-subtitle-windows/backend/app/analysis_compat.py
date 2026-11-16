"""
analysis_compat.py - 목차 결과(schema v5)를 조립·검증하고 reference 결과 파일(km101.json) 형식으로 투영한다.

전체 흐름에서의 위치:
  Analyses._generate_result → assemble()   : analyze() 결과에 실행 정보를 붙여 저장할 결과를 만든다
  다운로드(analysis_routes, batch_download) → saved_km101() : 목차 결과 + 현재 전체 요약(있으면) → km101 JSON

km101 투영의 필드와 순서는 reference_project/요약 결과파일/km101.json 과 같다(docs/RESULT_JSON_FORMAT_20261101).
전체 요약·키워드는 summary_runs 의 현재 결과에서 가져오고, 아직 없으면 빈 문자열·빈 목록이다.
"""
import json
import time
from pathlib import PurePath

from .analysis_schema import (Km101Projection, capture_source, render_original_scripts, render_saved_scripts,
                              snapshot_hash, source_hash, validate_source)
from .analysis_validation import closed, fail

SCHEMA_VERSION = 5  # anchor 목차(제목·소제목·구간 요약) 결과 형식. analysis_status.CURRENT_SCHEMA 가 이 값을 쓴다.
USER_EDITED = 'user_edited'  # 사용자가 제목·소제목·구간 요약을 고친 결과의 review_status(생성 직후는 automatic_draft)


def validate_result(result, source):
    """결과가 고정 입력(source)과 정확히 대응하는지 검증하고, 검증된 source 를 돌려준다.

    검사: 형식 버전, 입력 해시·revision·영상 정보 일치, 목차 ID·소유 범위·시각·제목 근거(validate_new_chapters),
          목차 결과에 전체 요약·키워드가 섞이지 않았는지(그것은 summary_runs 의 몫이다).
    """
    from .analysis_topics import ANALYSIS_KIND, validate_new_chapters
    source = validate_source(source, require_text=True)
    if (type(result.get('schema_version')) is not int or result['schema_version'] != SCHEMA_VERSION
            or result.get('snapshot_hash') != snapshot_hash(source)
            or result.get('input_hash') != source_hash(source.segments)
            or result.get('source_revision') != source.source_revision
            or result.get('media') != source.media.model_dump(mode='json', exclude={'job_id'})):
        fail('RESULT_SOURCE_MISMATCH', '분석 결과와 고정 입력이 일치하지 않습니다.')
    validate_new_chapters(result.get('chapters'), source, edited=result.get('review_status') == USER_EDITED)
    if (result.get('analysis_kind') != ANALYSIS_KIND
            or any(key in result for key in ('summary', 'summary_evidence', 'keywords', 'tags'))):
        fail('RESULT_INVALID', '목차 결과에 전체 요약 또는 키워드를 포함할 수 없습니다.')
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
    """정수 ms → km101 형식 'HH:MM:SS'(reference _sec_to_srt_ts 처럼 초로 반올림)."""
    seconds = round(ms / 1000)
    minutes, seconds = divmod(seconds, 60)
    hours, minutes = divmod(minutes, 60)
    return f'{hours:02}:{minutes:02}:{seconds:02}'


def km101(result, source, summary=None, saved=None, questions=None):
    """결과와 고정 입력으로 km101 JSON 을 만든다.

    입력: summary - summary_runs 의 현재 결과 dict({'summary', 'tags', ...}) 또는 None
          questions - question_runs 의 현재 결과 dict({'chapters': [{chapter_id, question_answer}]}) 또는 None
          saved   - 수정 대본(*_correction)을 만들 지금 저장본. None 이면 고정 입력(source)으로 만든다.
                    목차를 만든 뒤 문구만 고친 저장도 최종 JSON 에 들어가야 하기 때문이다.
    출력 local[0] 의 내용(순서는 km101.json 과 같다):
      contents_text / timeline_text : 목차 제목·소제목·구간 요약과 시작·끝 시각(초),
                                      timeline_text[i].question_answer = 그 목차의 AIHub 형식 문항(없으면 [])
      input_key / input_name / tag_text / 대본 4종 / summary / ko2en 3종("")
    """
    if result.get('schema_version') != SCHEMA_VERSION:
        fail('SCHEMA_UPGRADE_REQUIRED', 'JSON을 받으려면 목차를 갱신해주세요.')
    source = validate_result(result, source)
    original_srt, original_full = render_original_scripts(source)
    saved_srt, saved_full = render_saved_scripts(saved or source)
    whole = str((summary or {}).get('summary', '') or '')
    tags = [str(tag) for tag in (summary or {}).get('tags', []) if str(tag).strip()]
    # 2026-11-14~16 에 만든 문항에는 모델 해설(explanation)이 남아 있다. 해설은 폐기했으므로 JSON 에서 뺀다.
    asked = {item['chapter_id']: [{key: value for key, value in entry.items() if key != 'explanation'}
                                  for entry in item['question_answer']]
             for item in (questions or {}).get('chapters', [])}
    contents, timeline = [], []
    for chapter in result['chapters']:
        subtitles = chapter['subtitle'] or [chapter['title']]
        contents.append(dict(main_title=chapter['title'], subtitle=subtitles))
        timeline.append(dict(timeline_start=km101_clock(chapter['start_ms']), timeline_end=km101_clock(chapter['end_ms']),
                             timeline_title=chapter['title'], timeline_subtitle=subtitles,
                             timeline_summary=chapter['summary'],
                             question_answer=asked.get(chapter['id'], [])))
    local = dict(contents_text=contents, timeline_text=timeline, input_key=source.media.job_id,
                 input_name=PurePath(source.media.filename).stem, tag_text=tags,
                 timestamp_script=original_srt, timestamp_script_correction=saved_srt,
                 full_script=original_full, full_script_correction=saved_full, summary=whole,
                 ko2en_timestamp_script='', ko2en_full_script='', ko2en_summary='')
    value = dict(tag_all_text=tags, summary_all_text=whole, error_message='', local=[local])
    return closed(Km101Projection, value).model_dump(mode='json')


def current_summary(db, result, table='summary_runs', revision='summary_revision'):
    """이 목차를 기준으로 완료된 전체 요약(또는 문제) 결과(없으면 None). 목차 해시가 같아야 현재 결과다."""
    from .summary_context import chapter_digest
    if not db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (table,)).fetchone():
        return None
    row = db.execute(f"""SELECT s.result FROM {table} s JOIN analysis_requests r ON r.job_id=s.job_id
        WHERE r.id=? AND s.state='completed' ORDER BY s.{revision} DESC LIMIT 1""",
                     (result['request_id'],)).fetchone()
    if row is None:
        return None
    try:
        value = json.loads(row['result'])
        return value if value['diagnostics']['chapter_hash'] == chapter_digest(result['chapters']) else None
    except (ValueError, TypeError, KeyError):
        return None


def saved_km101(db, result):
    """DB에 저장된 결과의 고정 입력과 현재 요약을 찾아 km101 JSON 을 만든다(다운로드용).

    수정 대본은 지금 저장본으로 만든다(analysis_status.current 가 구성이 같음을 이미 확인했다).
    """
    if result.get('schema_version') != SCHEMA_VERSION:
        fail('SCHEMA_UPGRADE_REQUIRED', 'JSON을 받으려면 목차를 갱신해주세요.')
    row = db.execute('SELECT source_snapshot FROM analysis_requests WHERE id=?', (result['request_id'],)).fetchone()
    if row is None:
        fail('SNAPSHOT_INVALID', '분석 기준 입력을 찾을 수 없습니다. 다시 생성해주세요.')
    source = validate_source(row['source_snapshot'])
    return km101(result, source, current_summary(db, result), capture_source(db, source.media.job_id),
                 current_summary(db, result, 'question_runs', 'question_revision'))
