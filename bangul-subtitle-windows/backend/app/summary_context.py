"""
summary_context.py - 전체 요약에 쓸 목차를 저장된 목차 결과에서 가져와 원문 자막 ID 에 묶는다.

전체 흐름에서의 위치:
  summary_service 가 요약 요청을 만들 때 capture_chapters(db, source) 로 가장 최근 완료 목차를 읽고,
  chapter_digest 로 목차 해시를 남긴다. summary_generation.generate 는 prepare_chapters 로 다시 검증한다.
  workflow_status 는 chapter_digest 로 "목차가 바뀌어 요약이 낡았는지"를 화면에 표시한다.
  문제 생성(question_generation.generate)도 같은 prepare_chapters·chapter_digest 를 쓴다.
  analysis_compat(km101 내보내기)은 저장된 요약·문제가 지금 목차의 것인지 chapter_digest 로 가르고,
  analysis_overview(요약 직접 수정)는 고친 결과에 지금 목차의 chapter_digest 를 적는다.

원칙:
  1. 이 모듈은 경계를 만들지 않는다. 목차의 ID·제목·소유 자막·시각을 그대로 쓴다.
  2. 소유 자막이 원문과 어긋나면(ID·시각·소유권 변경) 새 경계로 재해석하지 않고 실패한다
     (사용자가 목차를 갱신해야 한다). 문구만 고친 자막은 제목을 단서로 다시 쓸 수 있다.
     오류 코드는 원인에 따라 다르다: 목차가 없거나 필드가 이상하면 SUMMARY_CHAPTERS_REQUIRED,
     소유 자막 ID 목록이 원문과 다르면 PARTITION_INCOMPLETE, 목차 시각이 소유 자막과 다르면 TIME_MISMATCH
     (뒤 둘은 analysis_validation.validate_coverage 가 낸다). 모두 409 DomainError 다.
  3. 모델·네트워크를 쓰지 않는다. STT 저장 트랜잭션 안에서도 불린다(summary_service.register).

주요 공개 함수:
    capture_chapters(db, source)       - DB 의 가장 최근 완료 목차를 읽어 검증한다
    prepare_chapters(source, chapters) - 주어진 목차 목록을 검증해 필요한 필드만 남긴다
    chapter_digest(chapters)           - 목차 목록의 해시(요약·문제가 어느 목차로 만들어졌는지 묶는 값)

의존:
    analysis_validation - fail, validate_coverage
    json_text           - compact_json (목차 해시)
    이 파일을 쓰는 모듈: summary_service, summary_generation, question_generation, workflow_status,
                         analysis_compat, analysis_overview
"""
import hashlib   # 목차 해시(SHA256)
import json      # 저장 목차 JSON 읽기

# fail: 오류 코드가 붙은 409 DomainError, validate_coverage: 목차들이 글자 있는 자막 전체를 빠짐없이·겹치지 않게
# 소유하는지와 목차 시각을 검사한다(목차 생성 쪽과 같은 검사).
from .analysis_validation import fail, validate_coverage
# compact_json: 공백 없는 구분자로, 키를 넣은 순서 그대로 쓰는 JSON 문자열. chapter_digest 가 CHAPTER_KEYS 순서로
# dict 를 만들어 넘기므로 같은 목차면 언제나 같은 해시가 나온다.
from .json_text import compact_json

# 목차 해시와 요약 입력에 쓰는 목차 필드. 저장 목차(analysis_runs.result 의 chapters[])에 이 키가 모두 있어야 한다.
#   id(목차 ID 문자열), title(제목), subtitle(소제목 문자열 목록), summary(구간 요약, 빈 문자열 가능),
#   owned_segment_ids(소유한 자막 줄 ID 목록, 시간 순서), start_ms·end_ms(정수 ms)
# 순서가 해시 입력 순서다. 키를 더하거나 순서를 바꾸면 저장된 모든 요약·문제의 chapter_hash 가 달라져 낡은 것이 된다.
CHAPTER_KEYS = ('id', 'title', 'subtitle', 'summary', 'owned_segment_ids', 'start_ms', 'end_ms')


def chapter_digest(chapters):
    """목차 목록의 SHA256(필드 순서 고정). 요약·문제의 체크포인트와 결과 diagnostics 에 chapter_hash 로 저장된다.

    입력: chapters - CHAPTER_KEYS 를 모두 가진 dict 목록(prepare_chapters 결과 또는 저장 목차의 chapters[])
    출력: 16진 문자열 64자. CHAPTER_KEYS 밖의 키(_source_revision 등)는 해시에 들지 않는다.
    주의: 제목·소제목·구간 요약 문구만 바뀌어도 값이 달라진다(그 목차로 만든 요약·문제가 낡은 것이 된다).
          키가 빠진 목차가 있으면 KeyError 다.
    """
    return hashlib.sha256(compact_json([{key: chapter[key] for key in CHAPTER_KEYS}
                                        for chapter in chapters]).encode()).hexdigest()


def prepare_chapters(source, chapters=None):
    """목차를 검증해 [{id, title, subtitle, summary, owned_segment_ids, start_ms, end_ms, _source_revision}] 로 돌려준다.

    호출: capture_chapters, summary_service(고정된 chapter_snapshot 재검증), summary_generation.generate,
          question_generation.generate
    입력: source - 고정 입력(자막), chapters - 저장 목차(없으면 측정용으로 "영상 전체" 한 목차를 만든다)
    출력: CHAPTER_KEYS 의 값만 남긴 새 dict 목록(입력 순서 유지). _source_revision 은 입력에 있으면 그 값,
          없으면 source.source_revision 이다.
    실패: 목차가 없거나 필드·형식이 이상하거나 ID 가 중복이면 SUMMARY_CHAPTERS_REQUIRED,
          소유 자막 ID 를 이은 것이 글자 있는 원문 자막 ID 전체와 다르면 PARTITION_INCOMPLETE,
          목차의 start_ms·end_ms 가 소유한 첫·마지막 자막의 시각과 다르면 TIME_MISMATCH.
    주의: 형식 검사는 id·title(비지 않은 문자열), owned_segment_ids·subtitle(목록), summary(문자열)까지만 본다.
          제목·요약의 내용은 보지 않는다.
    """
    if chapters is None:
        # 단독 평가 스크립트 호환용. 제품 서비스는 저장된 목차를 반드시 넘기며 이 합성 목차를 쓰지 않는다.
        rows = [row for row in source.segments if row.text.strip()]
        chapters = [dict(id='chapter-001', title='영상 전체', subtitle=[], summary='',
                         owned_segment_ids=[row.id for row in rows],
                         start_ms=rows[0].start_ms, end_ms=rows[-1].end_ms)] if rows else []  # W2: 빈 자막뿐이면 정해진 오류로
    if not isinstance(chapters, list) or not chapters:
        fail('SUMMARY_CHAPTERS_REQUIRED', '전체 요약에 사용할 목차와 제목을 먼저 준비해주세요.')
    # 목차마다 필요한 키만 뽑는다. 키가 없거나(KeyError) 목차가 dict 가 아니거나(TypeError) 형이 다르면
    # 손상된 저장 목차로 보고 같은 오류 코드로 실패한다.
    result = []
    for chapter in chapters:
        try:
            item = {key: chapter[key] for key in CHAPTER_KEYS}
            item['_source_revision'] = chapter.get('_source_revision', source.source_revision)
            if (not isinstance(item['id'], str) or not item['id'] or not isinstance(item['title'], str)
                    or not item['title'].strip() or not isinstance(item['owned_segment_ids'], list)
                    or not isinstance(item['subtitle'], list) or not isinstance(item['summary'], str)):
                raise ValueError()
            result.append(item)
        except (KeyError, TypeError, ValueError):
            fail('SUMMARY_CHAPTERS_REQUIRED', '저장 목차와 자막의 대응 관계를 확인하지 못했습니다. 목차를 갱신해주세요.')
    if len({item['id'] for item in result}) != len(result):
        fail('SUMMARY_CHAPTERS_REQUIRED', '목차 ID가 중복되어 전체 요약을 작성하지 않았습니다.')
    # 목차들이 글자 있는 자막 전체를 빠짐없이, 겹치지 않게, 시간 순서대로 소유하는지와 목차 시각을 확인한다.
    # 자막 줄이 더해지거나 빠지거나 시각이 바뀐 저장본이면 여기서 걸린다(문구만 바뀐 저장본은 통과한다).
    validate_coverage(result, source.segments)
    return result


def capture_chapters(db, source):
    """영상의 가장 최근 완료 목차(analysis_runs)를 읽어 prepare_chapters 로 검증한다.

    호출: summary_service (요청 생성·상태 계산·복구·실행, 호출자 트랜잭션 또는 연결 안)
    입력: db - SQLite 연결, source - 지금 자막의 고정 입력(source.media.job_id 로 영상을 찾는다)
    출력: prepare_chapters 결과. _source_revision 은 그 목차를 만든 자막 revision 이다.
    실패: 완료 목차가 없거나 저장 결과를 읽지 못하면 SUMMARY_CHAPTERS_REQUIRED, 그 밖은 prepare_chapters 와 같다.
    주의: analysis_revision 이 가장 큰 completed 행 하나만 본다. 진행 중인 새 목차 실행은 보지 않는다.
          읽기만 한다.
    """
    row = db.execute("SELECT result,source_revision FROM analysis_runs WHERE job_id=? AND state='completed' ORDER BY analysis_revision DESC LIMIT 1",
                     (source.media.job_id,)).fetchone()
    if not row:
        fail('SUMMARY_CHAPTERS_REQUIRED', '목차와 제목이 준비되면 전체 요약을 작성할 수 있습니다.')
    # 문구만 바뀐 저장은 제목을 단서로 다시 쓸 수 있다. 바뀐 ID·시각·소유권을
    # 새 목차 경계로 몰래 재해석하지는 않는다(prepare_chapters 의 소유권 검사가 막는다).
    # W3: 손상된 저장 목차(null·문자열 원소 등)도 같은 오류 코드로 처리하도록 dict() 까지 try 안에서 한다
    try:
        chapters = [dict(chapter, _source_revision=row['source_revision'])
                    for chapter in json.loads(row['result'])['chapters']]
    except (ValueError, TypeError, KeyError):
        fail('SUMMARY_CHAPTERS_REQUIRED', '저장 목차를 읽지 못했습니다. 목차를 갱신해주세요.')
    return prepare_chapters(source, chapters)
