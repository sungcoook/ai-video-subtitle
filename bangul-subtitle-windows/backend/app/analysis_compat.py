"""
analysis_compat.py - 목차 결과(schema v5)를 조립·검증하고 reference 결과 파일(km101.json) 형식으로 투영한다.

전체 흐름에서의 위치:
  Analyses._generate_result → assemble()   : analyze() 결과에 실행 정보를 붙여 저장할 결과를 만든다
  다운로드(analysis_routes, batch_download) → saved_km101() : 목차 결과 + 현재 전체 요약(있으면) → km101 JSON
  수정 모드 저장(analysis_overview.save) → validate_result() : 사용자가 고친 목차의 형식을 다시 검사한다
  화면의 JSON 보기·결과 표·CSV 도 saved_km101() 의 결과에서 나온다(analysis_routes.download, analysis_exports).

두 가지 결과 형식:
  저장 형식(schema v5) - analysis_runs.result 의 JSON. 시각은 정수 ms, 목차는 자막 ID 로 소유 범위를 가진다.
                         실행 정보(analysis_id·pipeline·provenance·execution 등)가 붙어 있다.
  km101 투영           - 내보내기 전용. 시각은 초 단위 "HH:MM:SS", 대본 4종과 전체 요약·태그·문항이 함께 들어간다.
                         저장하지 않고 요청 때마다 저장 형식에서 다시 만든다.

km101 투영의 필드와 순서는 reference_project/요약 결과파일/km101.json 과 같다(docs/RESULT_JSON_FORMAT_20261101).
전체 요약·키워드는 summary_runs 의 현재 결과에서 가져오고, 아직 없으면 빈 문자열·빈 목록이다.
문항은 question_runs 의 현재 결과에서 가져오고, 없으면 목차마다 빈 목록이다(ENGINEERING 7.3).

핵심 원칙:
  - 결과 단위는 영상 한 개다. km101 의 local 배열에는 항상 영상 하나만 들어간다.
  - 목차 결과에는 전체 요약·키워드를 넣지 않는다(validate_result 가 막는다). 그것은 요약 작업의 몫이다.
  - 투영은 Km101Projection(extra 금지)으로 닫아 검증한다. 형식이 어긋나면 내보내지 않고 OUTPUT_INVALID 다.

주요 공개 함수:
  assemble        - 실행 결과 조립(저장 전)        validate_result - 결과와 고정 입력의 대응 검사
  km101           - 결과 → km101 사전(순수 함수)   saved_km101     - DB 에서 재료를 모아 km101 호출
  current_summary - 이 목차에 묶인 완료 요약·문제 결과 찾기
  km101_clock     - 정수 ms → "HH:MM:SS"

의존:
    analysis_schema     - Km101Projection, 고정 입력 검증·해시(validate_source·snapshot_hash·source_hash),
                          지금 저장본 읽기(capture_source), 대본 렌더(render_original_scripts·render_saved_scripts)
    analysis_validation - closed, fail
    analysis_topics     - ANALYSIS_KIND, validate_new_chapters (지연 import)
    summary_context     - chapter_digest (지연 import)
  이 파일을 쓰는 모듈: analysis_service(assemble), analysis_status(SCHEMA_VERSION), analysis_routes(saved_km101),
    analysis_overview(USER_EDITED·validate_result), batch_download(saved_km101, 지연 import)
"""
import json                  # current_summary: summary_runs·question_runs 의 result 열(JSON 문자열) 읽기
import time                  # assemble: created_at(초)
from pathlib import PurePath  # km101 input_name: 영상 파일 이름에서 확장자 떼기(경로 구분자는 이미 없다)

# 고정 입력(SourceSnapshot) 계약과 km101 투영 모델, 입력 해시, 대본 렌더 함수.
from .analysis_schema import (Km101Projection, capture_source, render_original_scripts, render_saved_scripts,
                              snapshot_hash, source_hash, validate_source)
# closed - pydantic 계약으로 엄격 검증, fail - 오류 코드가 붙은 409 를 던진다.
from .analysis_validation import closed, fail

SCHEMA_VERSION = 5  # anchor 목차(제목·소제목·구간 요약) 결과 형식. analysis_status.CURRENT_SCHEMA 가 이 값을 쓴다.
USER_EDITED = 'user_edited'  # 사용자가 제목·소제목·구간 요약을 고친 결과의 review_status(생성 직후는 automatic_draft)


def validate_result(result, source):
    """결과가 고정 입력(source)과 정확히 대응하는지 검증하고, 검증된 source 를 돌려준다.

    검사: 형식 버전, 입력 해시·revision·영상 정보 일치, 목차 ID·소유 범위·시각·제목 근거(validate_new_chapters),
          목차 결과에 전체 요약·키워드가 섞이지 않았는지(그것은 summary_runs 의 몫이다).

    호출: assemble(저장 직전), km101(내보내기 직전), analysis_overview.save(수정 모드 저장 직전).
    입력: result - 저장 형식 결과 사전, source - SourceSnapshot 또는 그 JSON 문자열(결과를 만든 고정 입력)
    출력: 검증된 SourceSnapshot.
    실패(모두 409 DomainError): RESULT_SOURCE_MISMATCH(다른 입력의 결과), RESULT_INVALID(종류가 다르거나
          요약·키워드 키가 있음), 목차 검증 코드(PARTITION_INVALID 등), 고정 입력 오류는 SourceContractError.
    주의: review_status 가 'user_edited' 면 제목 근거·한국어 검사를 건너뛴다(사람이 쓴 숫자·한자 허용).
          소유 범위·시각·형식 검사는 그대로 한다.
    """
    # 지연 import: 목차 파이프라인 모듈(analysis_topics → analysis_anchor·analysis_embedding)은 이 함수를 처음 부를 때 읽는다.
    # 지금 코드에는 이 둘 사이의 순환 import 가 없다(analysis_topics 는 이 파일을 import 하지 않는다).
    from .analysis_topics import ANALYSIS_KIND, validate_new_chapters
    source = validate_source(source, require_text=True)
    # 1) 결과가 이 고정 입력에서 나왔는지: 형식 버전(정확히 int 5), snapshot_hash, input_hash, 자막 revision,
    #    영상 정보(job_id 를 뺀 filename·sha256·duration_ms)가 모두 같아야 한다.
    if (type(result.get('schema_version')) is not int or result['schema_version'] != SCHEMA_VERSION
            or result.get('snapshot_hash') != snapshot_hash(source)
            or result.get('input_hash') != source_hash(source.segments)
            or result.get('source_revision') != source.source_revision
            or result.get('media') != source.media.model_dump(mode='json', exclude={'job_id'})):
        fail('RESULT_SOURCE_MISMATCH', '분석 결과와 고정 입력이 일치하지 않습니다.')
    # 2) 목차 목록 자체의 형식·소유권·시각.
    validate_new_chapters(result.get('chapters'), source, edited=result.get('review_status') == USER_EDITED)
    # 3) 종류가 anchor 목차이고, 요약 작업의 필드(summary·summary_evidence·keywords·tags)가 최상위에 없어야 한다.
    #    목차마다의 구간 요약(chapters[i].summary)은 목차 결과의 일부이며 이 검사의 대상이 아니다.
    if (result.get('analysis_kind') != ANALYSIS_KIND
            or any(key in result for key in ('summary', 'summary_evidence', 'keywords', 'tags'))):
        fail('RESULT_INVALID', '목차 결과에 전체 요약 또는 키워드를 포함할 수 없습니다.')
    return source


def assemble(source, payload, run, identity, metrics):
    """analyze() 출력(payload)에 실행 ID·입력 해시·모델 신원·측정치를 붙여 저장할 결과를 만든다.

    호출: Analyses._generate_result.
    입력: source - 검증된 SourceSnapshot, payload - analysis_topics.analyze 의 반환 사전
          run - analysis_runs 행 사전(id·analysis_revision·request_id·pipeline 을 읽는다)
          identity - 모델 신원(provenance 로 저장), metrics - 이번 실행의 측정치(execution 으로 저장)
    출력: 저장 형식 결과 사전(schema v5). payload 의 키(analysis_kind·chapters·diagnostics·snapshot_hash 등)에
          schema_version, analysis_id, analysis_revision, source_revision, input_hash, request_id, pipeline,
          provenance, execution, media, review_status='automatic_draft', created_at(초) 을 더한다.
    주의: 돌려주기 전에 validate_result 로 한 번 더 검사한다. 통과하지 못한 결과는 저장되지 않는다.
          analysis_id 는 수정 모드 저장이 "화면이 불러온 그 결과인가"를 가릴 때 쓴다(OverviewBody.analysis_run_id).
    """
    result = dict(payload, schema_version=SCHEMA_VERSION,
                  analysis_id=run['id'], analysis_revision=run['analysis_revision'],
                  source_revision=source.source_revision, input_hash=source_hash(source.segments),
                  request_id=run['request_id'], pipeline=run['pipeline'], provenance=identity, execution=metrics,
                  media=source.media.model_dump(mode='json', exclude={'job_id'}),
                  review_status='automatic_draft', created_at=time.time())
    validate_result(result, source)
    return result


def km101_clock(ms):
    """정수 ms → km101 형식 'HH:MM:SS'(reference _sec_to_srt_ts 처럼 초로 반올림).

    예: 12000 → '00:00:12', 3599600 → '01:00:00'. 시는 2자리로 채우고 100시간 이상이면 자릿수가 늘어난다.
    주의: round 는 은행가 반올림이라 정확히 .5초는 짝수 초로 간다(500 → '00:00:00', 1500 → '00:00:02').
          반대 방향 변환은 analysis_schema.clock_ms 다.
    """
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

    호출: saved_km101(실제 다운로드 경로). DB 를 읽지 않는 순수 함수라 테스트가 직접 부르기도 한다.
    입력: result - 저장 형식 결과 사전(schema v5), source - 그 결과를 만든 고정 입력
    출력: Km101Projection 으로 검증한 뒤 다시 풀어낸 JSON 호환 사전(키 순서는 계약의 선언 순서).
    실패(409): SCHEMA_UPGRADE_REQUIRED(옛 형식 결과), validate_result 의 코드들, OUTPUT_INVALID(투영이 계약과 다름).
    """
    # 1) 형식 버전을 먼저 보고(옛 결과에는 "갱신" 안내 문구를 준다), 결과와 고정 입력의 대응을 검사한다.
    if result.get('schema_version') != SCHEMA_VERSION:
        fail('SCHEMA_UPGRADE_REQUIRED', 'JSON을 받으려면 목차를 갱신해주세요.')
    source = validate_result(result, source)
    # 2) 대본 4종: 원본 2종은 고정 입력의 인식 원본에서, 수정 2종은 saved(지금 저장본)에서 만든다.
    original_srt, original_full = render_original_scripts(source)
    saved_srt, saved_full = render_saved_scripts(saved or source)
    # 3) 전체 요약과 태그. 요약이 없으면 ""·[]. 공백뿐인 태그는 뺀다(Km101Projection 의 Nonempty 를 통과하도록).
    whole = str((summary or {}).get('summary', '') or '')
    tags = [str(tag) for tag in (summary or {}).get('tags', []) if str(tag).strip()]
    # 4) 문항을 목차 ID 로 묶는다. 예전에 완료된 문항 결과에는 모델 해설(explanation) 키가 남아 있을 수 있다.
    #    해설은 폐기했고 QuestionAnswerEntry 가 extra 금지라 그대로 두면 투영이 실패하므로 여기서 뺀다
    #    (ENGINEERING 7.3 km101).
    asked = {item['chapter_id']: [{key: value for key, value in entry.items() if key != 'explanation'}
                                  for entry in item['question_answer']]
             for item in (questions or {}).get('chapters', [])}
    # 5) 목차마다 contents_text 항목과 timeline_text 항목을 같은 순서로 만든다.
    contents, timeline = [], []
    for chapter in result['chapters']:
        # km101 은 소제목이 1개 이상이어야 한다. 소제목이 없는 목차는 제목을 소제목 자리에 넣는다.
        subtitles = chapter['subtitle'] or [chapter['title']]
        contents.append(dict(main_title=chapter['title'], subtitle=subtitles))
        timeline.append(dict(timeline_start=km101_clock(chapter['start_ms']), timeline_end=km101_clock(chapter['end_ms']),
                             timeline_title=chapter['title'], timeline_subtitle=subtitles,
                             timeline_summary=chapter['summary'],
                             question_answer=asked.get(chapter['id'], [])))
    # 6) 영상 하나의 13개 필드. input_name 은 영상 파일 이름에서 확장자를 뗀 값, ko2en 3종은 항상 빈 문자열이다.
    local = dict(contents_text=contents, timeline_text=timeline, input_key=source.media.job_id,
                 input_name=PurePath(source.media.filename).stem, tag_text=tags,
                 timestamp_script=original_srt, timestamp_script_correction=saved_srt,
                 full_script=original_full, full_script_correction=saved_full, summary=whole,
                 ko2en_timestamp_script='', ko2en_full_script='', ko2en_summary='')
    # 7) 최상위: 전체 태그·요약을 local[0] 과 같은 값으로 한 번 더 싣고, 계약으로 닫아 검증한 뒤 사전으로 푼다.
    value = dict(tag_all_text=tags, summary_all_text=whole, error_message='', local=[local])
    return closed(Km101Projection, value).model_dump(mode='json')


def current_summary(db, result, table='summary_runs', revision='summary_revision'):
    """이 목차를 기준으로 완료된 전체 요약(또는 문제) 결과(없으면 None). 목차 해시가 같아야 현재 결과다.

    호출: saved_km101 이 두 번 부른다. 기본 인자로 전체 요약(summary_runs·summary_revision),
          ('question_runs', 'question_revision') 로 목차별 문제.
    입력: db - 열린 연결, result - 저장 형식 목차 결과(request_id·chapters 를 읽는다)
          table·revision - 실행 테이블 이름과 그 순번 열 이름. f-string 으로 SQL 에 들어가므로 이 파일의
                           고정 값만 넘긴다(외부 입력 금지).
    출력: 그 테이블의 가장 최근 완료 실행의 result 사전. 아래 경우는 None:
          테이블이 아직 없음(서비스를 켜지 않은 DB), 완료 실행이 없음, JSON 을 읽지 못함,
          diagnostics.chapter_hash 가 지금 목차의 해시(summary_context.chapter_digest)와 다름.
    주의: 화면의 요약 상태(Summaries.saved_is_current)는 설정 지문·자막 구성까지 보지만 여기서는 목차 해시만
          본다. 그래서 요약 설정이 바뀐 뒤에도 내보내기에는 이전 요약이 실린다(ENGINEERING 8.6 에 적힌 차이).
    """
    from .summary_context import chapter_digest   # 지연 import: 목차 목록 → 요약이 묶여 있는 목차 해시
    # 요약·문제 테이블은 각 서비스가 만든다. 서비스 없이 만든 DB(테스트 등)에서는 없을 수 있다.
    if not db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (table,)).fetchone():
        return None
    # 목차 요청(r.id = result.request_id)의 영상에 속한 완료 실행 가운데 순번이 가장 큰 것 하나.
    # JOIN 은 요청 ID 를 영상 ID 로 바꾸는 용도다(실행을 요청 단위가 아니라 영상 단위로 찾는다).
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

    호출: analysis_routes.download(format 이 km101·csv·table·zip 일 때), batch_download(일괄 ZIP 의 목차 형식).
    입력: db - 트랜잭션 안인 연결(capture_source 가 요구한다), result - current(required=True) 가 준 결과 사전
    출력: km101 JSON 호환 사전.
    재료를 읽는 곳:
      고정 입력 - analysis_requests.source_snapshot (result.request_id 로 찾는다)
      전체 요약 - summary_runs 의 현재 결과(current_summary)
      문항      - question_runs 의 현재 결과(current_summary)
      수정 대본 - 지금 저장본(capture_source). 목차를 만든 뒤 문구만 고친 저장도 반영된다
    실패(409): SCHEMA_UPGRADE_REQUIRED(옛 형식), SNAPSHOT_INVALID(요청 행이 없음), km101 의 코드들.
    주의: 저장된 고정 입력이 계약과 달라 validate_source·capture_source 가 SourceContractError 를 내면 여기서
          DomainError 로 바꾸지 않는다. 라우트에서 그대로 올라가면 main 의 일반 예외 처리(500)로 간다.
    """
    if result.get('schema_version') != SCHEMA_VERSION:
        fail('SCHEMA_UPGRADE_REQUIRED', 'JSON을 받으려면 목차를 갱신해주세요.')
    row = db.execute('SELECT source_snapshot FROM analysis_requests WHERE id=?', (result['request_id'],)).fetchone()
    if row is None:
        fail('SNAPSHOT_INVALID', '분석 기준 입력을 찾을 수 없습니다. 다시 생성해주세요.')
    source = validate_source(row['source_snapshot'])
    # 인자 순서: 결과, 고정 입력, 현재 전체 요약, 지금 저장본(수정 대본용), 현재 문항.
    return km101(result, source, current_summary(db, result), capture_source(db, source.media.job_id),
                 current_summary(db, result, 'question_runs', 'question_revision'))
