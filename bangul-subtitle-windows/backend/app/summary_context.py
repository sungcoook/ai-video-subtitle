"""
summary_context.py - 전체 요약에 쓸 목차를 저장된 목차 결과에서 가져와 원문 자막 ID 에 묶는다.

전체 흐름에서의 위치:
  summary_service 가 요약 요청을 만들 때 capture_chapters(db, source) 로 가장 최근 완료 목차를 읽고,
  chapter_digest 로 목차 해시를 남긴다. summary_generation.generate 는 prepare_chapters 로 다시 검증한다.
  workflow_status 는 chapter_digest 로 "목차가 바뀌어 요약이 낡았는지"를 화면에 표시한다.

원칙:
  1. 이 모듈은 경계를 만들지 않는다. 목차의 ID·제목·소유 자막·시각을 그대로 쓴다.
  2. 소유 자막이 원문과 어긋나면(ID·시각·소유권 변경) 새 경계로 재해석하지 않고 SUMMARY_CHAPTERS_REQUIRED
     로 실패한다(사용자가 목차를 갱신해야 한다). 문구만 고친 자막은 제목을 단서로 다시 쓸 수 있다.

의존:
    analysis_validation - fail, validate_coverage
    json_text           - compact_json (목차 해시)
"""
import hashlib
import json

from .analysis_validation import fail, validate_coverage
from .json_text import compact_json

# 목차 해시와 요약 입력에 쓰는 목차 필드
CHAPTER_KEYS = ('id', 'title', 'subtitle', 'summary', 'owned_segment_ids', 'start_ms', 'end_ms')


def chapter_digest(chapters):
    """목차 목록의 SHA256(필드 순서 고정). 요약 체크포인트·요청의 chapter_hash 로 저장된다."""
    return hashlib.sha256(compact_json([{key: chapter[key] for key in CHAPTER_KEYS}
                                        for chapter in chapters]).encode()).hexdigest()


def prepare_chapters(source, chapters=None):
    """목차를 검증해 [{id, title, subtitle, summary, owned_segment_ids, start_ms, end_ms, _source_revision}] 로 돌려준다.

    입력: source - 고정 입력(자막), chapters - 저장 목차(없으면 측정용으로 "영상 전체" 한 목차를 만든다)
    실패: 필드·형식이 이상하거나 ID 중복, 원문 소유권 불일치 → SUMMARY_CHAPTERS_REQUIRED / PARTITION_INCOMPLETE
    """
    if chapters is None:
        # 단독 평가 스크립트 호환용. 제품 서비스는 저장된 목차를 반드시 넘기며 이 합성 목차를 쓰지 않는다.
        rows = [row for row in source.segments if row.text.strip()]
        chapters = [dict(id='chapter-001', title='영상 전체', subtitle=[], summary='',
                         owned_segment_ids=[row.id for row in rows],
                         start_ms=rows[0].start_ms, end_ms=rows[-1].end_ms)] if rows else []  # W2: 빈 자막뿐이면 정해진 오류로
    if not isinstance(chapters, list) or not chapters:
        fail('SUMMARY_CHAPTERS_REQUIRED', '전체 요약에 사용할 목차와 제목을 먼저 준비해주세요.')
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
    validate_coverage(result, source.segments)
    return result


def capture_chapters(db, source):
    """영상의 가장 최근 완료 목차(analysis_runs)를 읽어 prepare_chapters 로 검증한다.

    호출: summary_service (요청 생성·상태 계산, 호출자 트랜잭션 안)
    출력: prepare_chapters 결과. _source_revision 은 그 목차를 만든 자막 revision 이다.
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
