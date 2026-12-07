"""
segment_edits.py - 사용자가 고친 자막(텍스트 수정·병합·분할·시간 수정)을 검증하고 "현재 자막"을 읽는다.

자막 저장 구조(왜 이렇게 나뉘는가):
  segments 테이블   음성 인식 직후의 자막 행. original_text 는 트리거로 수정이 막혀 있다(원본 보존).
                    텍스트만 고친 경우에는 saved_text 열만 바뀐다.
  revisions 테이블  저장할 때마다 그 시점 자막 전체의 사본(JSON)을 revision 번호와 함께 남긴다.
                    병합·분할처럼 "구조"를 바꾼 저장본은 행마다 source_ids(어느 원본 행에서 왔는지)를 가진다.
  current_segments() 는 최신 revision 이 구조 편집본이면 그것을, 아니면 segments 행을 돌려준다.

호출:
  store.save / store.preview         → normalize_changes(), normalize_structure()
  store(결과·렌더·미리보기), batch_download(계획·ZIP 고정), dictionary_learning(저장본 비교) → current_segments()
  video_routes → DRAFT_ID(검토 요청의 저장 전 줄 허용), subtitle_import → MAX_TEXT_CHARS(자막 파일 한 줄 상한)

의존:
    adaptive_segmentation - TIME_EPSILON (시각 비교 부동소수 오차 1e-6초)
    errors                - DomainError (화면용 한글 오류)
    subtitle_exports      - timestamp (겹침 오류 문구의 시각 표시)
"""
# 표준 라이브러리: json(revisions.content 풀기), math(유한한 수 검사), re(초안 ID 정규식)
import json
import math
import re

# 시각 비교 부동소수 허용 오차(초). 겹침·영상 길이 비교에 쓴다.
from .adaptive_segmentation import TIME_EPSILON
# 화면에 한글 문구와 HTTP 상태 코드로 전달되는 업무 오류(여기서는 모두 400)
from .errors import DomainError
# 초 → 'HH:MM:SS,mmm' 변환(겹침 오류 문구에서 ',' 를 '.' 로 바꿔 쓴다)
from .subtitle_exports import timestamp

MAX_SEGMENTS = 100000                   # 한 영상에서 다룰 수 있는 최대 자막 행 수
MAX_TEXT_CHARS = 10000                  # 자막 한 행의 최대 글자 수
# 화면에서 새로 만든(아직 저장 전) 자막 행 ID. 'draft:' + 소문자 16진 32자. fullmatch 로 쓴다.
# 구조 편집 저장본에서는 이 ID 가 그대로 남는다(저장 뒤에도 'draft:' 로 시작할 수 있다).
DRAFT_ID = re.compile(r'draft:[a-f0-9]{32}')


def current_segments(db, job_id):
    """job_id 영상의 현재 자막 행 목록(시간순). 각 행은 id·start·end·original_text·saved_text 를 가진다.

    호출: store(result·preview·save·create_render 등), batch_download(_plan·_snapshot), dictionary_learning
    입력: db - 호출자가 연 sqlite3 연결(트랜잭션은 호출자가 정한다), job_id - 영상 ID
    출력: 사전 목록. 구조 편집본이면 revisions.content 의 행(source_ids 포함), 아니면 segments 행 전체 열.
          자막이 아직 없으면 빈 목록.
    주의: 최신 revision 이 텍스트만 고친 저장본이면 그 사본이 아니라 segments 행(saved_text 가 이미 갱신됨)을 읽는다.
          구조 편집본 판정은 '모든 행에 source_ids 가 있음'이다.
    """
    latest = db.execute('SELECT content FROM revisions WHERE job_id=? ORDER BY revision DESC LIMIT 1',
                        (job_id,)).fetchone()
    if latest:
        rows = json.loads(latest['content'])
        if rows and all('source_ids' in row for row in rows):
            return rows
    return [dict(row) for row in db.execute('SELECT * FROM segments WHERE job_id=? ORDER BY sequence', (job_id,))]


def normalize_changes(rows, changes):
    """텍스트만 고친 변경 목록을 검증하고 {자막 ID: 정리된 문구} 로 돌려준다.

    호출: store.save·store.preview(텍스트 변경), normalize_structure(초안 줄마다 문구 검사에 재사용)
    입력: rows - 현재 자막 행, changes - [{'id', 'text'}] (화면에서 바뀐 행만 온다)
    정리: 줄바꿈을 \\n 으로 통일한다.
    거부: 없는 ID·중복 ID, 빈 문구, 빈 줄(\\n\\n — SRT 에서 자막 구분자와 겹친다), NUL 문자, 10,000자 초과
    """
    allowed = {row['id'] for row in rows}
    if len({change['id'] for change in changes}) != len(changes) or any(change['id'] not in allowed for change in changes):
        raise DomainError('자막 구간 ID가 유효하지 않습니다.')
    normalized = {}
    for change in changes:
        text = change['text'].replace('\r\n', '\n').replace('\r', '\n')
        if not text.strip() or '\n\n' in text or '\x00' in text or len(text) > MAX_TEXT_CHARS:
            raise DomainError('자막 문구는 비어 있거나 빈 줄을 포함할 수 없으며 최대 10,000자입니다.')
        normalized[change['id']] = text
    return normalized


def normalize_structure(db, job, items):
    """구조 편집 초안(병합·분할·시간 수정·추가)을 검증해 저장할 자막 행 목록으로 만든다.

    호출: store.save·store.preview(구조 초안이 있을 때), subtitle_reflow_preview(Store.preview 를 거쳐)
    입력: db - 호출자의 연결, job - jobs 행(id·duration 을 읽는다),
          items - 화면 SegmentEditor 가 보낸 전체 자막 [{'id','start','end','text','source_ids'}]
    출력: revisions 에 저장할 행 목록. original_text 는 source_ids 가 가리키는 원본 문구를 이어 붙인 것이다
          (원본 비교 화면이 이 연결로 저장본과 원본을 짝지어 보여 준다).
    검사:
      - ID 가 현재 자막에 있거나 새 초안 ID(draft:...)이고 중복이 없음
      - 시작 < 끝, 0 이상, 영상 길이 이하
      - 앞 자막과 시간이 겹치지 않음(겹치면 몇 번 자막이 몇 초 겹치는지 알려 준다)
      - source_ids 가 실제 원본 행만 가리킴(중복 없음. 빈 목록이면 original_text 가 빈 문자열인 새 줄이다)
      - 시작 시각이 앞 줄보다 이르지 않음, 문구는 normalize_changes 규칙
    실패: 모두 DomainError(400). 하나라도 어기면 아무 줄도 돌려주지 않는다.
    """
    # baseline - 인식 원본 행(source_ids 가 가리킬 수 있는 대상), current - 지금 저장본의 행(기존 ID 허용 목록)
    baseline = {row['id']: dict(row) for row in db.execute('SELECT * FROM segments WHERE job_id=?', (job['id'],))}
    current = {row['id']: row for row in current_segments(db, job['id'])}
    if not items or len(items) > MAX_SEGMENTS:
        raise DomainError('자막 구간은 1개 이상 100,000개 이하이어야 합니다.')
    seen, rows = set(), []
    frontier = None   # (지금까지 끝 시각이 가장 늦은 자막, 그 번호) — 겹침 검사 기준
    for index, item in enumerate(items, 1):
        segment_id, start, end = item['id'], item['start'], item['end']
        if segment_id in seen or (segment_id not in current and not DRAFT_ID.fullmatch(segment_id)):
            raise DomainError('중복되거나 유효하지 않은 편집 구간 ID입니다.')
        seen.add(segment_id)
        times_valid = all(not isinstance(value, bool) and isinstance(value, (int, float)) and math.isfinite(value)
                          for value in (start, end))
        if (not times_valid or start < 0 or start >= end
                or (job['duration'] > 0 and end > job['duration'] + TIME_EPSILON)):
            raise DomainError('시간 역전·겹침·0초 구간 또는 영상 길이 초과를 확인해주세요.')
        # 겹침은 바로 앞 줄이 아니라 지금까지 끝이 가장 늦은 줄과 비교한다(긴 줄 하나가 여러 줄을 덮는 경우도 잡는다).
        if frontier:
            other, number = frontier
            overlap_start, overlap_end = max(start, other['start']), min(end, other['end'])
            if overlap_end - overlap_start > TIME_EPSILON:
                def stamp(value):
                    return timestamp(value).replace(',', '.')
                raise DomainError(f"{number:03}번 자막 ({stamp(other['start'])} ~ {stamp(other['end'])})과 "
                                  f"{index:03}번 자막 ({stamp(start)} ~ {stamp(end)})이 "
                                  f"{stamp(overlap_start)} ~ {stamp(overlap_end)} 구간에서 "
                                  f"{overlap_end - overlap_start:.3f}초 겹쳐 저장할 수 없습니다.")
        if rows and start < rows[-1]['start']:
            raise DomainError(f'{index:03}번 자막의 시작 시각이 앞선 자막보다 이릅니다. 자막 순서를 확인해주세요.')
        sources = item['source_ids']
        if len(set(sources)) != len(sources) or any(source not in baseline for source in sources):
            raise DomainError('AI 원본 구간의 출처가 유효하지 않습니다.')
        if frontier is None or end > frontier[0]['end']:
            frontier = (item, index)
        text = normalize_changes([{'id': segment_id}], [{'id': segment_id, 'text': item['text']}])[segment_id]
        rows.append(dict(id=segment_id, job_id=job['id'], sequence=index, start=start, end=end,
                         original_text=' '.join(baseline[source]['original_text'] for source in sources),
                         saved_text=text, source_ids=sources))
    return rows
